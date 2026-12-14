"""Tests for Phase 3: 100-Day Journey History, migration, reconciliation, and upload integration."""

from __future__ import annotations

import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from backend.app import create_app
from backend.services.archive_manager import ArchiveManager
from backend.services.history_manager import HistoryManager
from tests.conftest import TEST_TOKEN, make_synthetic_mp4


def _seed_legacy_archive(archive_dir: Path, max_day: int = 10) -> dict[str, bytes]:
    seeded: dict[str, bytes] = {}
    for day in range(1, max_day + 1):
        data = make_synthetic_mp4(f"legacy-day-{day}".encode())
        path = archive_dir / f"Day{day}.mp4"
        path.write_bytes(data)
        seeded[path.name] = data
    return seeded


def test_legacy_migration_day1_to_day9_challenge_and_day10_test(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    seeded = _seed_legacy_archive(archive_dir, max_day=10)

    # Requires Bearer authentication and HTTPS for non-loopback
    assert client.get("/api/history").status_code == 401
    assert (
        client.get(
            "/api/history",
            environ_base={"REMOTE_ADDR": "192.168.1.90"},
            headers=auth_headers,
        ).status_code
        == 403
    )

    response = client.get("/api/history", headers=auth_headers)
    assert response.status_code == 200
    body = response.get_json()

    assert body["total_days"] == 100
    assert body["completed_count"] == 9
    assert body["test_count"] == 1
    assert body["excluded_count"] == 0
    assert body["remaining_count"] == 91
    assert body["progress_percent"] == 9.0
    assert body["missing_days"] == list(range(10, 101))
    assert body["gap_days"] == []
    assert body["upcoming_days"] == list(range(11, 101))

    days_by_num = {item["journal_day"]: item for item in body["days"]}
    for day in range(1, 10):
        item = days_by_num[day]
        assert item["status"] == "completed"
        assert item["entry_type"] == "challenge"
        assert item["metadata_source"] == "legacy_migration"
        assert item["recording_date"] is None
        assert item["uploaded_at_is_estimated"] is True
        assert item["archive_occupied"] is True

    day10 = days_by_num[10]
    assert day10["status"] == "test"
    assert day10["entry_type"] == "test"
    assert day10["metadata_source"] == "legacy_migration"
    assert day10["recording_date"] is None
    assert day10["archive_occupied"] is True

    # Day10 remains occupied so next automatic suggestion is Day11.
    next_resp = client.get("/api/archive/next", headers=auth_headers)
    assert next_resp.status_code == 200
    assert next_resp.get_json()["next_day"] == 11

    # No existing files modified; no paths or tokens exposed.
    for name, expected_bytes in seeded.items():
        assert (archive_dir / name).read_bytes() == expected_bytes
    raw_text = response.get_data(as_text=True)
    assert str(archive_dir) not in raw_text
    assert TEST_TOKEN not in raw_text


def test_migration_is_idempotent_and_preserves_explicit_user_updates(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    _seed_legacy_archive(archive_dir, max_day=10)

    first = client.get("/api/history", headers=auth_headers)
    assert first.status_code == 200
    assert first.get_json()["completed_count"] == 9

    # Explicitly change Day 10 from "test" to "excluded" and set a recording date on Day 9.
    patch10 = client.patch(
        "/api/history/10",
        headers=auth_headers,
        json={"entry_type": "excluded"},
    )
    assert patch10.status_code == 200
    assert patch10.get_json()["entry"]["entry_type"] == "excluded"

    patch9 = client.patch(
        "/api/history/9",
        headers=auth_headers,
        json={"recording_date": "2026-12-14"},
    )
    assert patch9.status_code == 200
    assert patch9.get_json()["entry"]["recording_date"] == "2026-12-14"

    # Simulate server restart / repeated reconciliation.
    restarted_app = create_app(
        config_overrides={
            "TESTING": True,
            "ARCHIVE_DIR": archive_dir,
            "UPLOAD_TOKEN": TEST_TOKEN,
            "MAX_UPLOAD_MB": 1,
        }
    )
    second = restarted_app.test_client().get("/api/history", headers=auth_headers)
    assert second.status_code == 200
    second_body = second.get_json()
    assert second_body["completed_count"] == 9
    assert second_body["test_count"] == 0
    assert second_body["excluded_count"] == 1

    days_by_num = {d["journal_day"]: d for d in second_body["days"]}
    assert days_by_num[10]["entry_type"] == "excluded"
    assert days_by_num[9]["recording_date"] == "2026-12-14"


def test_day100_completion_metrics(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    _seed_legacy_archive(archive_dir, max_day=100)
    # Force migration_completed=True first so Day10 isn't auto-marked test, or mark Day10 challenge
    client.get("/api/history", headers=auth_headers)
    client.patch("/api/history/10", headers=auth_headers, json={"entry_type": "challenge"})

    summary = client.get("/api/history", headers=auth_headers).get_json()
    assert summary["completed_count"] == 100
    assert summary["remaining_count"] == 0
    assert summary["progress_percent"] == 100.0
    assert summary["missing_days"] == []


def test_upload_creates_history_record_with_optional_recording_date_and_timeline_sorting(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    # Upload Day 15 recorded on 2026-12-05 (delayed upload)
    resp15 = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(make_synthetic_mp4(b"day15-delayed")), "VID_15.mp4"),
            "journal_day": "15",
            "recording_date": "2026-12-05",
        },
        content_type="multipart/form-data",
    )
    assert resp15.status_code == 201

    # Upload Day 12 recorded on 2026-12-10
    resp12 = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(make_synthetic_mp4(b"day12-later-date")), "VID_12.mp4"),
            "journal_day": "12",
            "recording_date": "2026-12-10",
        },
        content_type="multipart/form-data",
    )
    assert resp12.status_code == 201

    # Upload Day 16 with blank recording_date (unknown)
    resp16 = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(make_synthetic_mp4(b"day16-no-date")), "VID_16.mp4"),
            "recording_date": "",
        },
        content_type="multipart/form-data",
    )
    assert resp16.status_code == 201
    assert resp16.get_json()["data"]["day"] == 16

    # Invalid recording_date rejected
    bad_date = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(make_synthetic_mp4(b"bad-date")), "VID_bad.mp4"),
            "recording_date": "2026-02-30",
        },
        content_type="multipart/form-data",
    )
    assert bad_date.status_code == 400

    history = client.get("/api/history", headers=auth_headers).get_json()
    assert history["completed_count"] == 3
    assert history["remaining_count"] == 97
    assert history["progress_percent"] == 3.0
    assert 13 in history["gap_days"]
    assert 14 in history["gap_days"]
    assert 17 in history["upcoming_days"]

    # Chronological timeline orders by recording_date (2026-12-05 Day 15 before 2026-12-10 Day 12).
    timeline_days = [item["journal_day"] for item in history["timeline"]]
    assert timeline_days[:2] == [15, 12]
    assert timeline_days[2] == 16

    days_by_num = {d["journal_day"]: d for d in history["days"]}
    assert days_by_num[15]["recording_date"] == "2026-12-05"
    assert days_by_num[15]["uploaded_at"] is not None
    assert days_by_num[15]["uploaded_at_is_estimated"] is False
    assert days_by_num[15]["original_filename"] == "VID_15.mp4"
    assert days_by_num[16]["recording_date"] is None

    # ArchiveManager must ignore .journal_sync directory and history.json
    manager = ArchiveManager(archive_dir)
    assert manager.get_highest_day() == 16
    assert {p.name for p in manager.list_archived_mp4s()} == {
        "Day12.mp4",
        "Day15.mp4",
        "Day16.mp4",
    }


def test_deleted_archive_file_is_reconciled_from_history(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(make_synthetic_mp4(b"day1-keep")), "d1.mp4"),
            "journal_day": "1",
            "recording_date": "2026-12-01",
        },
        content_type="multipart/form-data",
    )
    client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(make_synthetic_mp4(b"day2-delete")), "d2.mp4"),
            "journal_day": "2",
            "recording_date": "2026-12-02",
        },
        content_type="multipart/form-data",
    )

    before = client.get("/api/history", headers=auth_headers).get_json()
    assert before["completed_count"] == 2

    # Simulate physical deletion of Day2.mp4 outside the app
    (archive_dir / "Day2.mp4").unlink()

    after = client.get("/api/history", headers=auth_headers).get_json()
    assert after["completed_count"] == 1
    assert after["remaining_count"] == 99
    assert [item["journal_day"] for item in after["timeline"]] == [1]


def test_history_recovers_if_manifest_save_fails_after_video_commit(
    client, archive_dir: Path, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_record(*_args, **_kwargs):
        raise OSError("Simulated history manifest write error")

    monkeypatch.setattr(HistoryManager, "record_upload_unlocked", failing_record)

    video_bytes = make_synthetic_mp4(b"video-must-survive-history-error")
    resp = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(video_bytes), "safe.mp4")},
        content_type="multipart/form-data",
    )
    # Video commit still succeeded
    assert resp.status_code == 201
    assert (archive_dir / "Day1.mp4").read_bytes() == video_bytes

    # Subsequent history read reconciles and recovers Day 1
    monkeypatch.undo()
    history = client.get("/api/history", headers=auth_headers).get_json()
    assert history["completed_count"] == 1
    assert history["days"][0]["saved_filename"] == "Day1.mp4"


def test_concurrent_uploads_update_history_atomically_without_losing_entries(
    app, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    payloads = [make_synthetic_mp4(f"concurrent-history-{i}".encode()) for i in range(5)]

    def do_upload(idx: int):
        local_client = app.test_client()
        return local_client.post(
            "/api/upload",
            headers=auth_headers,
            data={
                "video": (io.BytesIO(payloads[idx]), f"clip_{idx}.mp4"),
                "recording_date": f"2026-12-0{idx + 1}",
            },
            content_type="multipart/form-data",
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        responses = list(pool.map(do_upload, range(5)))

    assert all(r.status_code == 201 for r in responses)

    history = app.test_client().get("/api/history", headers=auth_headers).get_json()
    assert history["completed_count"] == 5
    assert len(history["timeline"]) == 5

    manifest_data = json.loads(
        (archive_dir / ".journal_sync" / "history.json").read_text(encoding="utf-8")
    )
    assert len(manifest_data["entries"]) == 5
    # Verify no leftover temp files in .journal_sync
    assert [p.name for p in (archive_dir / ".journal_sync").iterdir()] == ["history.json"]
