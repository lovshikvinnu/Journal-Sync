"""Integration and safety tests for POST /api/upload and GET /api/health."""

from __future__ import annotations

import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from backend.app import create_app
from tests.conftest import TEST_TOKEN, make_synthetic_mp4


def test_health_endpoint_remains_intact(client) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["application"] == "Journal Sync"
    assert payload["status"] == "ok"
    assert "version" in payload


def test_successful_upload_creates_canonical_filename_and_preserves_existing(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    existing_files: dict[str, bytes] = {}
    for day in range(1, 10):
        content = make_synthetic_mp4(f"existing-day-{day}".encode())
        file_path = archive_dir / f"Day{day}.mp4"
        file_path.write_bytes(content)
        existing_files[file_path.name] = content

    unrelated = archive_dir / "journal_notes.txt"
    unrelated.write_text("personal note", encoding="utf-8")

    new_video = make_synthetic_mp4(b"day-10-recording-bytes")
    expected_sha = hashlib.sha256(new_video).hexdigest()

    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(new_video), "VID20261214172534.mp4", "application/octet-stream")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 201
    body = response.get_json()
    assert body == {
        "status": "success",
        "message": "Journal video uploaded successfully",
        "data": {
            "day": 10,
            "filename": "Day10.mp4",
            "size_bytes": len(new_video),
            "sha256": expected_sha,
        },
    }

    created = archive_dir / "Day10.mp4"
    assert created.is_file()
    assert created.read_bytes() == new_video

    for name, expected_bytes in existing_files.items():
        assert (archive_dir / name).read_bytes() == expected_bytes
    assert unrelated.read_text(encoding="utf-8") == "personal note"


def test_path_traversal_filename_cannot_escape_archive(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    video_bytes = make_synthetic_mp4(b"traversal-test-payload")
    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(video_bytes), "../../outside/evil.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 201
    assert response.get_json()["data"]["filename"] == "Day1.mp4"
    assert (archive_dir / "Day1.mp4").is_file()
    assert not (archive_dir.parent / "evil.mp4").exists()


@pytest.mark.parametrize(
    "bad_filename",
    ["video.mov", "video.avi", "notes.txt", "no_extension", "clip.mp4.exe"],
)
def test_invalid_extension_rejected(
    client, archive_dir: Path, auth_headers: dict[str, str], bad_filename: str
) -> None:
    video_bytes = make_synthetic_mp4(b"valid-header-wrong-ext")
    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(video_bytes), bad_filename, "video/mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_empty_upload_rejected(client, archive_dir: Path, auth_headers: dict[str, str]) -> None:
    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(b""), "VID_empty.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


@pytest.mark.parametrize(
    "bad_payload",
    [
        b"not an mp4 file at all",
        b"RIFF\x00\x00\x00\x00AVI LIST",
        b"\x00\x00\x00\x18moov\x00\x00\x00\x00\x00\x00\x00\x00",
        b"\x00\x00\x00\x08ftypisom",  # truncated / invalid box size
        b"\x00\x00\x02\x00ftypisom\x00\x00\x00\x00",  # declared box_size > file size
        (20).to_bytes(4, "big") + b"ftypqt  \x00\x00\x00\x00qt  ",  # QuickTime only
    ],
)
def test_invalid_mp4_signature_rejected(
    client, archive_dir: Path, auth_headers: dict[str, str], bad_payload: bytes
) -> None:
    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(bad_payload), "spoofed.mp4", "video/mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 415
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_oversized_upload_rejected(client, archive_dir: Path, auth_headers: dict[str, str]) -> None:
    # app fixture sets MAX_UPLOAD_MB = 1 (1,048,576 bytes); 1 MiB + 70 KiB exceeds MAX_CONTENT_LENGTH too.
    oversized = make_synthetic_mp4(b"x" * (1024 * 1024 + 70 * 1024))
    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(oversized), "too_big.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 413
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_oversized_upload_without_max_content_length_rejected_by_stream_guard(
    archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    # Bypass Werkzeug MAX_CONTENT_LENGTH to verify UploadService streaming size guard.
    test_app = create_app(
        config_overrides={
            "TESTING": True,
            "ARCHIVE_DIR": archive_dir,
            "UPLOAD_TOKEN": TEST_TOKEN,
            "MAX_UPLOAD_MB": 1,
            "MAX_CONTENT_LENGTH": 10 * 1024 * 1024,
        }
    )
    oversized = make_synthetic_mp4(b"y" * (1024 * 1024 + 256))
    response = test_app.test_client().post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(oversized), "stream_too_big.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 413
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_default_max_upload_is_2048_mib_and_configurable(
    archive_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("JOURNAL_SYNC_MAX_UPLOAD_MB", raising=False)
    default_app = create_app(
        config_overrides={"TESTING": True, "ARCHIVE_DIR": archive_dir}
    )
    assert default_app.config["MAX_UPLOAD_MB"] == 2048
    assert default_app.config["MAX_CONTENT_LENGTH"] == (
        2048 * 1024 * 1024 + default_app.config["MULTIPART_OVERHEAD_BYTES"]
    )

    monkeypatch.setenv("JOURNAL_SYNC_MAX_UPLOAD_MB", "512")
    custom_app = create_app()
    assert custom_app.config["MAX_UPLOAD_MB"] == 512
    assert custom_app.config["MAX_CONTENT_LENGTH"] == (
        512 * 1024 * 1024 + custom_app.config["MULTIPART_OVERHEAD_BYTES"]
    )


def test_exact_limit_upload_succeeds_with_multipart_overhead(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    # Build a valid MP4 whose exact file size equals MAX_UPLOAD_MB (1 MiB = 1,048,576 bytes).
    # Multipart framing adds ~200 bytes, so MAX_CONTENT_LENGTH must allow that overhead.
    prefix = make_synthetic_mp4(b"")
    exact_size_payload = prefix + (b"z" * (1024 * 1024 - len(prefix)))
    assert len(exact_size_payload) == 1024 * 1024

    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(exact_size_payload), "exact_limit.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 201
    assert response.get_json()["data"]["size_bytes"] == 1024 * 1024
    assert (archive_dir / "Day1.mp4").stat().st_size == 1024 * 1024


def test_one_byte_over_limit_rejected_by_upload_service(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    # File is 1 MiB + 1 byte (under MAX_CONTENT_LENGTH overhead, but over MAX_UPLOAD_MB).
    prefix = make_synthetic_mp4(b"")
    over_by_one = prefix + (b"z" * (1024 * 1024 + 1 - len(prefix)))
    assert len(over_by_one) == 1024 * 1024 + 1

    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(over_by_one), "over_by_one.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 413
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_unexpected_staging_failure_cleans_up_temp_files(
    client, archive_dir: Path, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_fsync(_fd):
        raise OSError("Simulated I/O sync failure")

    monkeypatch.setattr("backend.services.upload_service.os.fsync", failing_fsync)

    video_bytes = make_synthetic_mp4(b"staging-failure-payload")
    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(video_bytes), "fail_stage.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 500
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_missing_authentication_rejected(client, archive_dir: Path) -> None:
    video_bytes = make_synthetic_mp4(b"unauth")
    response = client.post(
        "/api/upload",
        data={"video": (io.BytesIO(video_bytes), "clip.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 401
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_unconfigured_token_fails_closed(archive_dir: Path) -> None:
    unconfigured_app = create_app(
        config_overrides={
            "TESTING": True,
            "ARCHIVE_DIR": archive_dir,
            "UPLOAD_TOKEN": None,
        }
    )
    video_bytes = make_synthetic_mp4(b"fail-closed")
    response = unconfigured_app.test_client().post(
        "/api/upload",
        headers={"Authorization": "Bearer anything"},
        data={"video": (io.BytesIO(video_bytes), "clip.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 401
    assert list(archive_dir.iterdir()) == []


@pytest.mark.parametrize(
    "bad_auth_header",
    [
        "Bearer wrong-token",
        "Basic dXNlcjpwYXNz",
        "Bearer",
        "just-a-token",
    ],
)
def test_invalid_token_rejected(
    client, archive_dir: Path, bad_auth_header: str
) -> None:
    video_bytes = make_synthetic_mp4(b"bad-token")
    response = client.post(
        "/api/upload",
        headers={"Authorization": bad_auth_header},
        data={"video": (io.BytesIO(video_bytes), "clip.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 401
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_duplicate_video_content_rejected_with_409(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    video_bytes = make_synthetic_mp4(b"unique-journal-day-10")
    (archive_dir / "Day1.mp4").write_bytes(video_bytes)

    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(video_bytes), "different_client_name.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 409
    assert response.get_json() == {
        "status": "error",
        "message": "This video has already been uploaded",
    }
    assert [p.name for p in archive_dir.iterdir()] == ["Day1.mp4"]


def test_failed_upload_during_commit_leaves_no_final_or_temp_files(
    client, archive_dir: Path, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_replace(_src, _dst):
        raise OSError("Simulated disk commit failure")

    monkeypatch.setattr("backend.services.upload_service.os.replace", failing_replace)

    video_bytes = make_synthetic_mp4(b"commit-failure-payload")
    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(video_bytes), "fail_commit.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 500
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_error_responses_do_not_expose_internal_paths(
    tmp_path: Path, auth_headers: dict[str, str]
) -> None:
    missing_dir = tmp_path / "secret_internal_archive_dir"
    broken_app = create_app(
        config_overrides={
            "TESTING": True,
            "ARCHIVE_DIR": missing_dir,
            "UPLOAD_TOKEN": TEST_TOKEN,
        }
    )
    video_bytes = make_synthetic_mp4(b"missing-dir")
    response = broken_app.test_client().post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(video_bytes), "clip.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 500
    body_text = response.get_data(as_text=True)
    assert "secret_internal_archive_dir" not in body_text
    assert str(tmp_path) not in body_text


def test_concurrent_distinct_uploads_never_overwrite(
    app, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    for day in range(1, 10):
        (archive_dir / f"Day{day}.mp4").write_bytes(make_synthetic_mp4(f"base-{day}".encode()))

    num_uploads = 6
    payloads = [make_synthetic_mp4(f"concurrent-video-{idx}".encode()) for idx in range(num_uploads)]

    def do_upload(idx: int):
        local_client = app.test_client()
        return local_client.post(
            "/api/upload",
            headers=auth_headers,
            data={"video": (io.BytesIO(payloads[idx]), f"VID_{idx}.mp4")},
            content_type="multipart/form-data",
        )

    with ThreadPoolExecutor(max_workers=num_uploads) as pool:
        responses = list(pool.map(do_upload, range(num_uploads)))

    assert all(resp.status_code == 201 for resp in responses)
    assigned_days = sorted(resp.get_json()["data"]["day"] for resp in responses)
    assert assigned_days == list(range(10, 10 + num_uploads))

    saved_shas = {
        hashlib.sha256((archive_dir / f"Day{day}.mp4").read_bytes()).hexdigest()
        for day in range(10, 10 + num_uploads)
    }
    expected_shas = {hashlib.sha256(p).hexdigest() for p in payloads}
    assert saved_shas == expected_shas


def test_concurrent_duplicate_uploads_allow_only_one(
    app, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    identical_payload = make_synthetic_mp4(b"same-video-raced-twice")

    def do_upload(_idx: int):
        local_client = app.test_client()
        return local_client.post(
            "/api/upload",
            headers=auth_headers,
            data={"video": (io.BytesIO(identical_payload), "same.mp4")},
            content_type="multipart/form-data",
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(do_upload, range(4)))

    statuses = sorted(resp.status_code for resp in responses)
    assert statuses == [201, 409, 409, 409]
    archive_files = [p.name for p in archive_dir.iterdir() if p.name != ".journal_sync"]
    assert archive_files == ["Day1.mp4"]
