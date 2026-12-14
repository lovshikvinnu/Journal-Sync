"""Tests for Upgrade 01: Manual Journal Day Selection."""

from __future__ import annotations

import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tests.conftest import make_synthetic_mp4


def _seed_days(archive_dir: Path, start: int, end: int) -> dict[str, bytes]:
    seeded: dict[str, bytes] = {}
    for day in range(start, end + 1):
        payload = make_synthetic_mp4(f"seeded-day-{day}".encode())
        path = archive_dir / f"Day{day}.mp4"
        path.write_bytes(payload)
        seeded[path.name] = payload
    return seeded


def test_default_day11_after_day10(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    _seed_days(archive_dir, 1, 10)

    response = client.get("/api/archive/next", headers=auth_headers)
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["next_day"] == 11
    assert payload["next_filename"] == "Day11.mp4"
    assert payload["available_days"] == list(range(11, 101))
    assert str(archive_dir) not in response.get_data(as_text=True)


def test_manual_day15_upload_and_automatic_day16_followup(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    seeded = _seed_days(archive_dir, 1, 10)

    day15_bytes = make_synthetic_mp4(b"manual-day-15-video")
    resp15 = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(day15_bytes), "VID20261214195500.mp4"),
            "journal_day": "15",
        },
        content_type="multipart/form-data",
    )

    assert resp15.status_code == 201
    data15 = resp15.get_json()["data"]
    assert data15["day"] == 15
    assert data15["filename"] == "Day15.mp4"
    assert (archive_dir / "Day15.mp4").read_bytes() == day15_bytes

    # Suggested next day after manual Day 15 should be Day 16 (highest + 1).
    next_resp = client.get("/api/archive/next", headers=auth_headers)
    assert next_resp.status_code == 200
    next_json = next_resp.get_json()
    assert next_json["next_day"] == 16
    assert next_json["next_filename"] == "Day16.mp4"
    assert 15 not in next_json["available_days"]
    assert 11 in next_json["available_days"]

    # Automatic upload (omitting journal_day) should assign Day 16.
    day16_bytes = make_synthetic_mp4(b"auto-day-16-video")
    resp16 = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(day16_bytes), "VID_auto.mp4")},
        content_type="multipart/form-data",
    )
    assert resp16.status_code == 201
    data16 = resp16.get_json()["data"]
    assert data16["day"] == 16
    assert data16["filename"] == "Day16.mp4"
    assert (archive_dir / "Day16.mp4").read_bytes() == day16_bytes

    # All seeded Day1..Day10 recordings must remain intact.
    for filename, expected_bytes in seeded.items():
        assert (archive_dir / filename).read_bytes() == expected_bytes


def test_missing_journal_day_falls_back_to_automatic_numbering(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    _seed_days(archive_dir, 1, 9)
    video_bytes = make_synthetic_mp4(b"auto-day-10")

    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={"video": (io.BytesIO(video_bytes), "clip.mp4")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 201
    assert response.get_json()["data"]["day"] == 10
    assert response.get_json()["data"]["filename"] == "Day10.mp4"


def test_existing_day_rejection_preserves_original_file(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    seeded = _seed_days(archive_dir, 1, 10)
    new_bytes = make_synthetic_mp4(b"attempt-overwrite-day-5")

    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(new_bytes), "overwrite.mp4"),
            "journal_day": "5",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 409
    assert response.get_json()["status"] == "error"
    assert (archive_dir / "Day5.mp4").read_bytes() == seeded["Day5.mp4"]
    assert sorted(p.name for p in archive_dir.iterdir()) == sorted(seeded.keys())


@pytest.mark.parametrize(
    "invalid_day",
    ["0", "101", "-1", "abc", "", "15.5", "1_5", "true"],
)
def test_invalid_day_numbers_and_bounds_rejected(
    client, archive_dir: Path, auth_headers: dict[str, str], invalid_day: str
) -> None:
    video_bytes = make_synthetic_mp4(b"invalid-day-payload")

    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(video_bytes), "clip.mp4"),
            "journal_day": invalid_day,
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert response.get_json()["status"] == "error"
    assert list(archive_dir.iterdir()) == []


def test_duplicate_content_rejected_even_with_manual_day(
    client, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    existing_bytes = make_synthetic_mp4(b"already-recorded-day-1")
    (archive_dir / "Day1.mp4").write_bytes(existing_bytes)

    response = client.post(
        "/api/upload",
        headers=auth_headers,
        data={
            "video": (io.BytesIO(existing_bytes), "reupload.mp4"),
            "journal_day": "25",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 409
    assert response.get_json() == {
        "status": "error",
        "message": "This video has already been uploaded",
    }
    assert [p.name for p in archive_dir.iterdir()] == ["Day1.mp4"]


def test_concurrent_uploads_targeting_same_manual_day_allow_only_one(
    app, archive_dir: Path, auth_headers: dict[str, str]
) -> None:
    payloads = [make_synthetic_mp4(f"race-day20-{idx}".encode()) for idx in range(4)]

    def attempt_upload(idx: int):
        local_client = app.test_client()
        return local_client.post(
            "/api/upload",
            headers=auth_headers,
            data={
                "video": (io.BytesIO(payloads[idx]), f"race_{idx}.mp4"),
                "journal_day": "20",
            },
            content_type="multipart/form-data",
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(attempt_upload, range(4)))

    statuses = sorted(resp.status_code for resp in responses)
    assert statuses == [201, 409, 409, 409]
    archive_files = [p.name for p in archive_dir.iterdir() if p.name != ".journal_sync"]
    assert archive_files == ["Day20.mp4"]

    winner_sha = hashlib.sha256((archive_dir / "Day20.mp4").read_bytes()).hexdigest()
    assert winner_sha in {hashlib.sha256(p).hexdigest() for p in payloads}
