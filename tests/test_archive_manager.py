"""Unit tests for ArchiveManager numbering, safety, and immutability."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.services.archive_manager import (
    ArchiveDirectoryError,
    ArchiveManager,
    FileCollisionError,
)
from tests.conftest import make_synthetic_mp4


def test_empty_archive_next_day_is_day1(archive_dir: Path) -> None:
    manager = ArchiveManager(archive_dir)
    assert manager.get_highest_day() == 0
    assert manager.get_next_day() == 1
    assert manager.get_next_filename() == "Day1.mp4"


def test_day1_to_day9_next_day_is_day10(archive_dir: Path) -> None:
    for day in range(1, 10):
        (archive_dir / f"Day{day}.mp4").write_bytes(make_synthetic_mp4(f"d{day}".encode()))

    manager = ArchiveManager(archive_dir)
    assert manager.get_highest_day() == 9
    assert manager.get_next_day() == 10
    assert manager.get_next_filename() == "Day10.mp4"


def test_day1_to_day10_next_day_is_day11(archive_dir: Path) -> None:
    for day in range(1, 11):
        (archive_dir / f"Day{day}.mp4").write_bytes(make_synthetic_mp4(f"d{day}".encode()))

    manager = ArchiveManager(archive_dir)
    assert manager.get_highest_day() == 10
    assert manager.get_next_day() == 11
    assert manager.get_next_filename() == "Day11.mp4"


def test_case_insensitive_matching_and_unrelated_files_ignored(archive_dir: Path) -> None:
    (archive_dir / "day1.MP4").write_bytes(make_synthetic_mp4(b"one"))
    (archive_dir / "DAY11.mp4").write_bytes(make_synthetic_mp4(b"eleven"))
    unrelated = archive_dir / "notes.txt"
    unrelated.write_text("keep me", encoding="utf-8")
    other_video = archive_dir / "VID20261214172534.mp4"
    other_video.write_bytes(make_synthetic_mp4(b"other"))

    manager = ArchiveManager(archive_dir)
    assert manager.get_highest_day() == 11
    assert manager.get_next_day() == 12
    assert manager.get_next_filename() == "Day12.mp4"
    assert unrelated.read_text(encoding="utf-8") == "keep me"
    assert other_video.exists()


def test_missing_archive_directory_raises_error(tmp_path: Path) -> None:
    manager = ArchiveManager(tmp_path / "does_not_exist")
    with pytest.raises(ArchiveDirectoryError):
        manager.get_next_day()


def test_reserve_next_destination_detects_collision(
    archive_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (archive_dir / "Day1.mp4").write_bytes(make_synthetic_mp4(b"existing"))
    manager = ArchiveManager(archive_dir)
    monkeypatch.setattr(manager, "get_next_day", lambda: 1)

    with pytest.raises(FileCollisionError):
        manager.reserve_next_destination()
