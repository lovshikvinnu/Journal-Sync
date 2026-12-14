"""Archive inspection, day numbering, and concurrency-safe destination reservation."""

from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

JOURNAL_FILENAME_PATTERN = re.compile(r"^day(\d+)\.mp4$", re.IGNORECASE)
MIN_JOURNAL_DAY = 1
MAX_JOURNAL_DAY = 100

_ARCHIVE_LOCKS: dict[Path, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class ArchiveError(Exception):
    """Base error for archive operations."""


class ArchiveDirectoryError(ArchiveError):
    """Raised when the configured archive directory is missing or invalid."""


class FileCollisionError(ArchiveError):
    """Raised when a target archive filename already exists."""


def _get_lock_for_path(resolved_dir: Path) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _ARCHIVE_LOCKS.get(resolved_dir)
        if lock is None:
            lock = threading.Lock()
            _ARCHIVE_LOCKS[resolved_dir] = lock
        return lock


class ArchiveManager:
    """Manages journal video numbering and safe path resolution inside an archive.

    Concurrency note:
        ``lock()`` uses an in-process ``threading.Lock`` keyed by the resolved
        archive directory path. These locking guarantees apply to a single
        Flask process (including multi-threaded development or WSGI servers)
        and do not coordinate across separate OS worker processes.
    """

    def __init__(self, archive_dir: Path | str) -> None:
        self.archive_dir: Path = Path(archive_dir).resolve()

    def ensure_archive_exists(self) -> None:
        """Verify the archive directory exists and is a directory."""
        if not self.archive_dir.exists() or not self.archive_dir.is_dir():
            raise ArchiveDirectoryError("Configured archive directory is unavailable.")

    @contextmanager
    def lock(self) -> Iterator[None]:
        """Serialize critical archive operations within a single Flask process.

        Callers must perform duplicate inspection, destination reservation, and
        the final atomic ``os.replace`` commit inside this context manager.
        """
        self.ensure_archive_exists()
        lock = _get_lock_for_path(self.archive_dir)
        with lock:
            yield

    def list_archived_mp4s(self) -> list[Path]:
        """Return existing MP4 files in the archive directory."""
        self.ensure_archive_exists()
        mp4_files = [
            entry
            for entry in self.archive_dir.iterdir()
            if entry.is_file() and entry.suffix.lower() == ".mp4"
        ]
        return sorted(mp4_files, key=lambda p: p.name.lower())

    def get_occupied_days(self) -> set[int]:
        """Return the set of existing Day<number>.mp4 numbers in the archive."""
        self.ensure_archive_exists()
        occupied: set[int] = set()
        for entry in self.archive_dir.iterdir():
            if not entry.is_file():
                continue
            match = JOURNAL_FILENAME_PATTERN.match(entry.name)
            if match:
                occupied.add(int(match.group(1)))
        return occupied

    def get_available_days(
        self, min_day: int = MIN_JOURNAL_DAY, max_day: int = MAX_JOURNAL_DAY
    ) -> list[int]:
        """Return unoccupied day numbers within [min_day, max_day] without exposing filenames."""
        occupied = self.get_occupied_days()
        return [day for day in range(min_day, max_day + 1) if day not in occupied]

    def get_highest_day(self) -> int:
        """Return the highest existing Day<number>.mp4 number, or 0 if none exist."""
        return max(self.get_occupied_days(), default=0)

    def get_next_day(self) -> int:
        """Return the next available journal day number."""
        return self.get_highest_day() + 1

    def get_next_filename(self) -> str:
        """Return the next canonical journal filename (e.g., Day10.mp4)."""
        return f"Day{self.get_next_day()}.mp4"

    def reserve_destination(self, requested_day: int | None = None) -> tuple[int, Path]:
        """Resolve and verify a non-colliding destination path for a target day.

        When ``requested_day`` is ``None``, automatically picks ``get_next_day()``.
        Callers should hold ``self.lock()`` across reservation and commit.
        """
        self.ensure_archive_exists()
        target_day = self.get_next_day() if requested_day is None else requested_day
        filename = f"Day{target_day}.mp4"
        destination = (self.archive_dir / filename).resolve()

        if destination.parent != self.archive_dir or not destination.is_relative_to(
            self.archive_dir
        ):
            raise ArchiveError("Resolved destination escaped archive directory.")

        existing_names = {
            entry.name.lower()
            for entry in self.archive_dir.iterdir()
            if entry.is_file()
        }
        if destination.exists() or filename.lower() in existing_names:
            raise FileCollisionError(f"Journal Day {target_day} already exists.")

        return target_day, destination

    def reserve_next_destination(self) -> tuple[int, Path]:
        """Compute and verify the next automatic day and destination path."""
        return self.reserve_destination(requested_day=None)
