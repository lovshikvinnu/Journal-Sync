"""Persistent 100-day journal history manifest, reconciliation, and legacy migration."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.services.archive_manager import (
    JOURNAL_FILENAME_PATTERN,
    MAX_JOURNAL_DAY,
    MIN_JOURNAL_DAY,
    ArchiveError,
    ArchiveManager,
)

logger = logging.getLogger("journal_sync.history")

METADATA_DIR_NAME = ".journal_sync"
HISTORY_FILENAME = "history.json"
HISTORY_SCHEMA_VERSION = 1

VALID_ENTRY_TYPES = {"challenge", "test", "excluded"}
LEGACY_TEST_DAYS = {10}


class HistoryValidationError(Exception):
    """Raised when a history update receives invalid input."""


class HistoryEntryNotFoundError(Exception):
    """Raised when trying to update a day that has no archived video."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _timestamp_to_utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class HistoryManager:
    """Manages persistent JSON metadata reconciled against physical archive files."""

    def __init__(self, archive_manager: ArchiveManager) -> None:
        self.archive_manager = archive_manager
        self.metadata_dir: Path = archive_manager.archive_dir / METADATA_DIR_NAME
        self.history_path: Path = self.metadata_dir / HISTORY_FILENAME

    def _scan_physical_journal_files(self) -> dict[int, Path]:
        self.archive_manager.ensure_archive_exists()
        found: dict[int, Path] = {}
        for entry in self.archive_manager.archive_dir.iterdir():
            if not entry.is_file():
                continue
            match = JOURNAL_FILENAME_PATTERN.match(entry.name)
            if match:
                day_num = int(match.group(1))
                found[day_num] = entry
        return found

    def _load_manifest_unlocked(self) -> dict[str, Any]:
        if not self.history_path.exists():
            return {
                "schema_version": HISTORY_SCHEMA_VERSION,
                "migration_completed": False,
                "entries": {},
            }

        try:
            raw = self.history_path.read_text(encoding="utf-8")
            parsed = json.loads(raw)
        except (OSError, json.JSONDecodeError) as exc:
            raise ArchiveError("Failed to read journal history manifest.") from exc

        if not isinstance(parsed, dict) or not isinstance(parsed.get("entries"), dict):
            raise ArchiveError("Journal history manifest has an invalid structure.")

        return {
            "schema_version": int(parsed.get("schema_version", HISTORY_SCHEMA_VERSION)),
            "migration_completed": bool(parsed.get("migration_completed", False)),
            "entries": dict(parsed["entries"]),
        }

    def _save_manifest_unlocked(self, manifest: dict[str, Any]) -> None:
        self.metadata_dir.mkdir(parents=True, exist_ok=True)
        resolved_meta_dir = self.metadata_dir.resolve()
        resolved_target = self.history_path.resolve()
        if resolved_target.parent != resolved_meta_dir:
            raise ArchiveError("Resolved history manifest path escaped metadata directory.")

        payload = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
        tmp_path: Path | None = None

        try:
            fd, tmp_name = tempfile.mkstemp(
                prefix=".__history_",
                suffix=".tmp",
                dir=resolved_meta_dir,
            )
            tmp_path = Path(tmp_name)
            try:
                handle = os.fdopen(fd, "w", encoding="utf-8")
            except Exception:
                os.close(fd)
                raise

            with handle as tmp_file:
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())

            os.replace(tmp_path, resolved_target)
            tmp_path = None
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _reconcile_unlocked(self, persist: bool = True) -> dict[str, Any]:
        """Reconcile manifest entries against physical Day<N>.mp4 files on disk."""
        manifest = self._load_manifest_unlocked()
        physical_files = self._scan_physical_journal_files()
        entries: dict[str, dict[str, Any]] = manifest["entries"]
        migration_completed = bool(manifest.get("migration_completed", False))
        dirty = False

        # 1. Remove stale entries whose physical archive files were deleted.
        for day_key in list(entries.keys()):
            try:
                day_num = int(day_key)
            except ValueError:
                del entries[day_key]
                dirty = True
                continue
            if day_num not in physical_files:
                logger.info("event=history_entry_removed_missing_file day=%d", day_num)
                del entries[day_key]
                dirty = True

        # 2. Migrate/adopt physical archive files not yet tracked in history.json.
        for day_num, file_path in sorted(physical_files.items()):
            day_key = str(day_num)
            stat_info = file_path.stat()

            if day_key not in entries:
                default_type = (
                    "test"
                    if (not migration_completed and day_num in LEGACY_TEST_DAYS)
                    else "challenge"
                )
                entries[day_key] = {
                    "journal_day": day_num,
                    "saved_filename": file_path.name,
                    "original_filename": None,
                    "recording_date": None,
                    "uploaded_at": _timestamp_to_utc_iso(stat_info.st_mtime),
                    "uploaded_at_is_estimated": True,
                    "file_size_bytes": stat_info.st_size,
                    "sha256": None,
                    "entry_type": default_type,
                    "metadata_source": "legacy_migration",
                }
                dirty = True
                logger.info(
                    "event=history_legacy_migrated day=%d entry_type=%s",
                    day_num,
                    default_type,
                )
            else:
                existing = entries[day_key]
                # Keep user/upload metadata intact; sync physical file size/name if needed.
                if existing.get("saved_filename") != file_path.name:
                    existing["saved_filename"] = file_path.name
                    dirty = True
                if existing.get("file_size_bytes") != stat_info.st_size:
                    existing["file_size_bytes"] = stat_info.st_size
                    dirty = True

        if not migration_completed:
            manifest["migration_completed"] = True
            dirty = True

        if dirty and persist:
            self._save_manifest_unlocked(manifest)

        return manifest

    def reconcile(self, persist: bool = True) -> dict[str, Any]:
        """Thread-safe manifest reconciliation against the physical archive."""
        with self.archive_manager.lock():
            return self._reconcile_unlocked(persist=persist)

    def find_by_queue_id_unlocked(self, queue_id: str) -> dict[str, Any] | None:
        """Return reconciled entry matching ``queue_id`` if its physical file exists."""
        manifest = self._reconcile_unlocked(persist=False)
        for entry in manifest["entries"].values():
            if entry.get("queue_id") == queue_id:
                return dict(entry)
        return None

    def find_by_queue_id(self, queue_id: str) -> dict[str, Any] | None:
        """Thread-safe lookup of an archived entry by client ``queue_id``."""
        with self.archive_manager.lock():
            manifest = self._reconcile_unlocked(persist=True)
            for entry in manifest["entries"].values():
                if entry.get("queue_id") == queue_id:
                    return dict(entry)
            return None

    def record_upload_unlocked(
        self,
        *,
        journal_day: int,
        saved_filename: str,
        original_filename: str | None,
        recording_date: str | None,
        file_size_bytes: int,
        sha256: str,
        queue_id: str | None = None,
        uploaded_at: str | None = None,
    ) -> dict[str, Any]:
        """Record a newly uploaded video in history.json (caller must hold archive lock)."""
        manifest = self._reconcile_unlocked(persist=False)
        entry = {
            "journal_day": journal_day,
            "saved_filename": saved_filename,
            "original_filename": original_filename,
            "recording_date": recording_date,
            "uploaded_at": uploaded_at or _utc_now_iso(),
            "uploaded_at_is_estimated": False,
            "file_size_bytes": file_size_bytes,
            "sha256": sha256,
            "queue_id": queue_id,
            "entry_type": "challenge",
            "metadata_source": "upload",
        }
        manifest["entries"][str(journal_day)] = entry
        manifest["migration_completed"] = True
        self._save_manifest_unlocked(manifest)
        logger.info(
            "event=history_upload_recorded day=%d recording_date=%s",
            journal_day,
            recording_date,
        )
        return dict(entry)

    def update_entry(
        self,
        journal_day: int,
        *,
        entry_type: str | None = None,
        recording_date: str | None = None,
        update_recording_date: bool = False,
    ) -> dict[str, Any]:
        """Explicitly update an existing archived day's classification or recording date."""
        if entry_type is not None and entry_type not in VALID_ENTRY_TYPES:
            raise HistoryValidationError(
                "entry_type must be one of: challenge, test, excluded"
            )

        with self.archive_manager.lock():
            manifest = self._reconcile_unlocked(persist=True)
            day_key = str(journal_day)
            if day_key not in manifest["entries"]:
                raise HistoryEntryNotFoundError(
                    f"No archived recording exists for Day {journal_day}"
                )

            entry = manifest["entries"][day_key]
            if entry_type is not None:
                entry["entry_type"] = entry_type
            if update_recording_date:
                entry["recording_date"] = recording_date

            self._save_manifest_unlocked(manifest)
            logger.info(
                "event=history_entry_updated day=%d entry_type=%s",
                journal_day,
                entry["entry_type"],
            )
            return dict(entry)

    def get_history_summary(self) -> dict[str, Any]:
        """Return progress metrics, 100-day grid statuses, missing days, and timeline."""
        manifest = self.reconcile(persist=True)
        entries: dict[str, dict[str, Any]] = manifest["entries"]

        highest_occupied_day = max((int(key) for key in entries), default=0)

        days: list[dict[str, Any]] = []
        timeline: list[dict[str, Any]] = []
        completed_count = 0
        test_count = 0
        excluded_count = 0
        missing_days: list[int] = []
        gap_days: list[int] = []
        upcoming_days: list[int] = []

        for day in range(MIN_JOURNAL_DAY, MAX_JOURNAL_DAY + 1):
            entry = entries.get(str(day))
            if entry is not None:
                entry_type = entry.get("entry_type", "challenge")
                if entry_type == "challenge":
                    status = "completed"
                    completed_count += 1
                elif entry_type == "test":
                    status = "test"
                    test_count += 1
                    missing_days.append(day)
                else:
                    status = "excluded"
                    excluded_count += 1
                    missing_days.append(day)

                day_item = {
                    "journal_day": day,
                    "status": status,
                    "entry_type": entry_type,
                    "saved_filename": entry.get("saved_filename"),
                    "original_filename": entry.get("original_filename"),
                    "recording_date": entry.get("recording_date"),
                    "uploaded_at": entry.get("uploaded_at"),
                    "uploaded_at_is_estimated": bool(
                        entry.get("uploaded_at_is_estimated", False)
                    ),
                    "file_size_bytes": entry.get("file_size_bytes"),
                    "sha256": entry.get("sha256"),
                    "metadata_source": entry.get("metadata_source"),
                    "archive_occupied": True,
                }
                days.append(day_item)
                timeline.append(day_item)
            else:
                if day <= highest_occupied_day:
                    status = "missing"
                    gap_days.append(day)
                else:
                    status = "upcoming"
                    upcoming_days.append(day)
                missing_days.append(day)

                days.append(
                    {
                        "journal_day": day,
                        "status": status,
                        "entry_type": None,
                        "saved_filename": None,
                        "original_filename": None,
                        "recording_date": None,
                        "uploaded_at": None,
                        "uploaded_at_is_estimated": False,
                        "file_size_bytes": None,
                        "sha256": None,
                        "metadata_source": None,
                        "archive_occupied": False,
                    }
                )

        # Sort chronological timeline by recording_date when available, else upload date.
        timeline.sort(
            key=lambda item: (
                item["recording_date"]
                or (item["uploaded_at"][:10] if item["uploaded_at"] else "9999-12-31"),
                item["uploaded_at"] or "",
                item["journal_day"],
            )
        )

        total_days = MAX_JOURNAL_DAY
        remaining_count = max(0, total_days - completed_count)
        progress_percent = round((completed_count / total_days) * 100, 1)

        return {
            "status": "ok",
            "total_days": total_days,
            "completed_count": completed_count,
            "remaining_count": remaining_count,
            "progress_percent": progress_percent,
            "test_count": test_count,
            "excluded_count": excluded_count,
            "missing_days": missing_days,
            "gap_days": gap_days,
            "upcoming_days": upcoming_days,
            "days": days,
            "timeline": timeline,
        }
