"""Tests for Phase 4: queue_id idempotency, status lookup, and offline PWA assets."""

from __future__ import annotations

import io
import json
from pathlib import Path

from backend.config import BASE_DIR
from tests.conftest import TEST_TOKEN, make_synthetic_mp4


def test_upload_status_endpoint_requires_auth_and_https(client, auth_headers: dict[str, str]) -> None:
    assert client.get("/api/upload/status/queue-id-12345").status_code == 401
    assert (
        client.get(
            "/api/upload/status/queue-id-12345",
            environ_base={"REMOTE_ADDR": "192.168.1.44"},
            headers=auth_headers,
        ).status_code
        == 403
    )
    assert client.get("/api/upload/status/bad!", headers=auth_headers).status_code == 400

    missing = client.get("/api/upload/status/queue-id-12345", headers=auth_headers)
    assert missing.status_code == 200
    assert missing.get_json() == {
        "status": "not_found",
        "queue_id": "queue-id-12345",
    }


def test_idempotent_queue_upload_and_status_reconciliation(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    video_bytes = make_synthetic_mp4(b"offline-queued-day-1-video")
    queue_id = "11111111-2222-4333-8444-555555555555"

    first = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(video_bytes), "VID_queued.mp4"),
            "journal_day": "1",
            "recording_date": "2026-12-10",
            "queue_id": queue_id,
        },
        content_type="multipart/form-data",
    )
    assert first.status_code == 201
    first_data = first.get_json()["data"]
    assert first_data["day"] == 1
    assert first_data["filename"] == "Day1.mp4"
    assert first_data["queue_id"] == queue_id

    # Query status endpoint (simulates phone recovering after lost response)
    status_resp = client.get(f"/api/upload/status/{queue_id}", headers=auth_headers)
    assert status_resp.status_code == 200
    status_json = status_resp.get_json()
    assert status_json["status"] == "committed"
    assert status_json["data"]["day"] == 1
    assert status_json["data"]["filename"] == "Day1.mp4"
    assert status_json["data"]["recording_date"] == "2026-12-10"
    assert str(archive_dir) not in status_resp.get_data(as_text=True)
    assert TEST_TOKEN not in status_resp.get_data(as_text=True)

    # Retrying POST /api/upload with the same video and queue_id replays safely without duplicate
    replay = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(video_bytes), "VID_queued.mp4"),
            "journal_day": "1",
            "recording_date": "2026-12-10",
            "queue_id": queue_id,
        },
        content_type="multipart/form-data",
    )
    assert replay.status_code == 200
    replay_data = replay.get_json()["data"]
    assert replay_data == first_data
    assert [p.name for p in archive_dir.iterdir() if p.name != ".journal_sync"] == ["Day1.mp4"]

    manifest = json.loads(
        (archive_dir / ".journal_sync" / "history.json").read_text(encoding="utf-8")
    )
    assert list(manifest["entries"].keys()) == ["1"]

    # Reusing the same queue_id with different video content must be rejected (409)
    different_video = make_synthetic_mp4(b"malicious-different-payload")
    mismatch = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(different_video), "other.mp4"),
            "queue_id": queue_id,
        },
        content_type="multipart/form-data",
    )
    assert mismatch.status_code == 409


def test_status_reconciles_deleted_file_and_enforces_day_and_sha_on_new_queue_id(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    video_bytes = make_synthetic_mp4(b"day1-queued-video")
    client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(video_bytes), "d1.mp4"),
            "journal_day": "1",
            "queue_id": "aaaa1111-2222-4333-8444-555555555555",
        },
        content_type="multipart/form-data",
    )

    # New queue_id targeting occupied Day 1 -> 409
    occupied = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(make_synthetic_mp4(b"other-content")), "d1_other.mp4"),
            "journal_day": "1",
            "queue_id": "bbbb1111-2222-4333-8444-555555555555",
        },
        content_type="multipart/form-data",
    )
    assert occupied.status_code == 409

    # New queue_id with duplicate SHA-256 -> 409
    dup_sha = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(video_bytes), "d2_dup.mp4"),
            "journal_day": "2",
            "queue_id": "cccc1111-2222-4333-8444-555555555555",
        },
        content_type="multipart/form-data",
    )
    assert dup_sha.status_code == 409

    # Delete Day1.mp4 -> status endpoint reconciles to not_found
    (archive_dir / "Day1.mp4").unlink()
    after_del = client.get(
        "/api/upload/status/aaaa1111-2222-4333-8444-555555555555",
        headers=auth_headers,
    )
    assert after_del.status_code == 200
    assert after_del.get_json()["status"] == "not_found"


def test_offline_pwa_assets_and_service_worker_rules(client) -> None:
    assert client.get("/js/db.js").status_code == 200

    sw_text = client.get("/sw.js").get_data(as_text=True)
    assert '"/js/db.js"' in sw_text
    assert '"/js/app.js"' in sw_text
    assert '"/css/style.css"' in sw_text
    assert '"/manifest.json"' in sw_text
    assert "handleNavigationRequest" in sw_text
    assert "handleStaticAssetRequest" in sw_text
    assert 'url.pathname.startsWith("/api/")' in sw_text
    assert 'event.request.headers.has("Authorization")' in sw_text
    assert '"/api/upload/status"' not in sw_text

    db_text = (BASE_DIR / "frontend" / "js" / "db.js").read_text(encoding="utf-8")
    assert "indexedDB" in db_text
    assert "localStorage" not in db_text
    assert "navigator.storage.estimate" in db_text
    assert "navigator.storage.persist" in db_text
    assert "QuotaExceededError" in db_text
    assert "reassignQueuedVideoDay" in db_text

    app_text = (BASE_DIR / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
    assert "DAY_OCCUPIED" in app_text
    assert "classifyQueueHttpFailure" in app_text
    assert "openDayReassignPanel" in app_text
    assert "ready_to_retry" in app_text
    assert "day_conflict" in app_text
    assert "isPermanent" in app_text


def test_day_collision_vs_duplicate_409_and_reassignment_upload(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    existing_bytes = make_synthetic_mp4(b"existing-day-1-video")
    queued_bytes = make_synthetic_mp4(b"offline-queued-clip-payload")
    queue_id = "12121212-3434-4567-89ab-abcdefabcdef"

    # Seed Day 1 on the backend while the phone was offline
    seed = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(existing_bytes), "day1_seed.mp4"),
            "journal_day": "1",
        },
        content_type="multipart/form-data",
    )
    assert seed.status_code == 201

    # Queued item tries Day 1 -> backend returns distinct DAY_OCCUPIED 409
    collision = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(queued_bytes), "24032.mp4"),
            "journal_day": "1",
            "recording_date": "2026-12-10",
            "queue_id": queue_id,
        },
        content_type="multipart/form-data",
    )
    assert collision.status_code == 409
    collision_json = collision.get_json()
    assert collision_json["status"] == "error"
    assert collision_json["error_code"] == "DAY_OCCUPIED"
    assert "Journal Day 1 already exists" in collision_json["message"]

    # Duplicate content on an empty day (Day 2) returns duplicate error without DAY_OCCUPIED
    duplicate = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(existing_bytes), "dup_clip.mp4"),
            "journal_day": "2",
            "queue_id": "23232323-3434-4567-89ab-abcdefabcdef",
        },
        content_type="multipart/form-data",
    )
    assert duplicate.status_code == 409
    duplicate_json = duplicate.get_json()
    assert duplicate_json == {
        "status": "error",
        "message": "This video has already been uploaded",
    }

    # Verify queue_id was NOT committed by the failed collision attempt
    pre_status = client.get(f"/api/upload/status/{queue_id}", headers=auth_headers)
    assert pre_status.status_code == 200
    assert pre_status.get_json()["status"] == "not_found"

    # Backend exposes latest available days for reassignment
    avail = client.get("/api/archive/next", headers=auth_headers)
    assert avail.status_code == 200
    avail_json = avail.get_json()
    assert 1 not in avail_json["available_days"]
    assert 2 in avail_json["available_days"]

    # After user explicitly reassigns to Day 2 and confirms retry, upload succeeds
    reassigned = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(queued_bytes), "24032.mp4"),
            "journal_day": "2",
            "recording_date": "2026-12-10",
            "queue_id": queue_id,
        },
        content_type="multipart/form-data",
    )
    assert reassigned.status_code == 201
    reassigned_data = reassigned.get_json()["data"]
    assert reassigned_data["day"] == 2
    assert reassigned_data["filename"] == "Day2.mp4"
    assert reassigned_data["queue_id"] == queue_id

    # Idempotent status check + history confirm Day 2 & preserved recording_date
    reconciled = client.get(f"/api/upload/status/{queue_id}", headers=auth_headers)
    assert reconciled.status_code == 200
    assert reconciled.get_json()["status"] == "committed"
    assert reconciled.get_json()["data"]["day"] == 2
    assert reconciled.get_json()["data"]["recording_date"] == "2026-12-10"

    history_resp = client.get("/api/history", headers=auth_headers)
    assert history_resp.status_code == 200
    day2_entry = next(
        entry for entry in history_resp.get_json()["days"] if entry["journal_day"] == 2
    )
    assert day2_entry["recording_date"] == "2026-12-10"
    assert day2_entry["saved_filename"] == "Day2.mp4"


def test_offline_unverified_day_omitted_syncs_and_ui_states_present(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    # Seed Day 1 so backend auto-assigns Day 2 when queued item omits journal_day
    seed_bytes = make_synthetic_mp4(b"seed-day1-for-offline-unverified-sync")
    assert (
        client.post(
            "/api/upload",
            headers=auth_headers,
            data={"video": (io.BytesIO(seed_bytes), "d1.mp4"), "journal_day": "1"},
            content_type="multipart/form-data",
        ).status_code
        == 201
    )

    queued_bytes = make_synthetic_mp4(b"queued-without-verified-day")
    queue_id = "34343434-5656-4789-8abc-def012345678"
    auto_sync = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(queued_bytes), "VID_offline_unverified.mp4"),
            "recording_date": "2026-12-12",
            "queue_id": queue_id,
        },
        content_type="multipart/form-data",
    )
    assert auto_sync.status_code == 201
    auto_data = auto_sync.get_json()["data"]
    assert auto_data["day"] == 2
    assert auto_data["filename"] == "Day2.mp4"
    assert auto_data["queue_id"] == queue_id

    status_resp = client.get(f"/api/upload/status/{queue_id}", headers=auth_headers)
    assert status_resp.status_code == 200
    assert status_resp.get_json()["status"] == "committed"
    assert status_resp.get_json()["data"]["day"] == 2
    assert status_resp.get_json()["data"]["recording_date"] == "2026-12-12"

    # Verify Phase 4.2 state separation & unverified day UI rules in frontend assets
    app_text = (BASE_DIR / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
    assert "verification_pending" in app_text
    assert "No saved token" in app_text
    assert "Waiting for laptop (Offline)" in app_text
    assert "Connect to laptop to confirm available days." in app_text
    assert "Auto-assign when laptop connects" in app_text
    assert "dayAvailabilityState" in app_text
    assert "Security Error" in app_text

    db_text = (BASE_DIR / "frontend" / "js" / "db.js").read_text(encoding="utf-8")
    assert "day_verified" in db_text

    sw_text = client.get("/sw.js").get_data(as_text=True)
    assert "journal-sync-shell-v8" in sw_text
