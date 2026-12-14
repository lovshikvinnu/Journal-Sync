"""Phase 2B.2 integration, disconnect cleanup, token secrecy, and PWA tests."""

from __future__ import annotations

import io
import logging
from pathlib import Path

import pytest
from werkzeug.exceptions import ClientDisconnected

from backend.config import BASE_DIR
from tests.conftest import TEST_TOKEN, make_synthetic_mp4


def test_health_exposes_max_upload_mb_without_token(client) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "ok"
    assert payload["max_upload_mb"] == 1
    assert TEST_TOKEN not in response.get_data(as_text=True)


def test_archive_next_requires_auth_and_tracks_day_numbering(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    # Missing token -> 401
    assert client.get("/api/archive/next").status_code == 401

    # Invalid token -> 401
    assert (
        client.get("/api/archive/next", headers={"Authorization": "Bearer wrong"}).status_code
        == 401
    )

    # Non-loopback HTTP -> 403
    assert (
        client.get(
            "/api/archive/next",
            environ_base={"REMOTE_ADDR": "192.168.1.50"},
            headers=auth_headers,
        ).status_code
        == 403
    )

    # Valid auth on empty archive -> Day 1
    first = client.get("/api/archive/next", headers=auth_headers)
    assert first.status_code == 200
    first_json = first.get_json()
    assert first_json["status"] == "ok"
    assert first_json["next_day"] == 1
    assert first_json["next_filename"] == "Day1.mp4"
    assert first_json["max_upload_mb"] == 1
    assert first_json["min_day"] == 1
    assert first_json["max_day"] == 100
    assert first_json["available_days"] == list(range(1, 101))

    # Upload Day 1 -> next day advances to Day 2
    video_bytes = make_synthetic_mp4(b"day-1-clip")
    upload_resp = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(video_bytes), "VID_001.mp4")},
        content_type="multipart/form-data",
    )
    assert upload_resp.status_code == 201
    assert upload_resp.get_json()["data"]["filename"] == "Day1.mp4"

    second = client.get("/api/archive/next", headers=auth_headers)
    assert second.status_code == 200
    assert second.get_json()["next_day"] == 2
    assert second.get_json()["next_filename"] == "Day2.mp4"
    assert str(archive_dir) not in second.get_data(as_text=True)


def test_client_disconnect_before_upload_service_leaves_no_files(
    client, archive_dir: Path, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from flask import Request

    monkeypatch.setattr(
        Request,
        "files",
        property(lambda _self: (_ for _ in ()).throw(ClientDisconnected())),
    )

    video_bytes = make_synthetic_mp4(b"disconnected-during-multipart")
    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(video_bytes), "cancelled.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_client_disconnect_mid_stream_cleans_up_staging_file(
    client, archive_dir: Path, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Force chunked staging write to fail mid-stream after staging file is created.
    def fail_mid_stream(_self, *_args, **_kwargs):
        raise ConnectionResetError("Client aborted upload mid-stream")

    monkeypatch.setattr("backend.services.upload_service.os.fsync", fail_mid_stream)

    video_bytes = make_synthetic_mp4(b"aborted-mid-stream")
    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(video_bytes), "aborted.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 500
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_no_token_exposure_in_frontend_assets_or_logs(
    client, archive_dir: Path, auth_headers: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    frontend_dir = BASE_DIR / "frontend"
    for rel_path in ("index.html", "js/app.js", "css/style.css", "sw.js", "manifest.json"):
        content = (frontend_dir / rel_path).read_text(encoding="utf-8")
        assert TEST_TOKEN not in content
        assert "sessionStorage" not in content
        assert "token=" not in content.lower()

    app_js = (frontend_dir / "js/app.js").read_text(encoding="utf-8")
    assert "localStorage" in app_js
    assert "Authorization" in app_js
    assert "XMLHttpRequest" in app_js
    assert '"/api/upload"' in app_js
    assert '"/api/archive/next"' in app_js
    assert '"/api/health"' in app_js

    index_html = (frontend_dir / "index.html").read_text(encoding="utf-8")
    assert 'id="upload-token-input"' in index_html
    assert 'type="password"' in index_html

    caplog.set_level(logging.DEBUG, logger="journal_sync")
    client.get("/api/archive/next", headers=auth_headers)
    client.get("/api/archive/next", headers={"Authorization": "Bearer secret-wrong-token-xyz"})
    client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(make_synthetic_mp4(b"log-check")), "clip.mp4")},
        content_type="multipart/form-data",
    )

    combined_logs = "\n".join(record.getMessage() for record in caplog.records)
    assert TEST_TOKEN not in combined_logs
    assert "secret-wrong-token-xyz" not in combined_logs


def test_service_worker_excludes_api_routes_from_cache(client) -> None:
    sw_resp = client.get("/sw.js")
    assert sw_resp.status_code == 200
    sw_text = sw_resp.get_data(as_text=True)

    assert 'url.pathname.startsWith("/api/")' in sw_text
    assert 'event.request.method !== "GET"' in sw_text
    assert '"/api/health"' not in sw_text
    assert '"/api/upload"' not in sw_text
    assert '"/api/archive/next"' not in sw_text
    assert '"/api/history"' not in sw_text
