"""Upload validation, duplicate detection, staging, and atomic commit service."""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from werkzeug.datastructures import FileStorage

from backend.services.archive_manager import (
    MAX_JOURNAL_DAY,
    MIN_JOURNAL_DAY,
    ArchiveError,
    ArchiveManager,
    FileCollisionError,
)
from backend.services.history_manager import HistoryManager

logger = logging.getLogger("journal_sync.upload")

CHUNK_SIZE = 1024 * 1024  # 1 MiB
INITIAL_HEADER_READ = 64 * 1024  # 64 KiB
MAX_FTYP_BOX_SIZE = 4096

_MP4_COMPATIBLE_BRANDS = {
    b"isom",
    b"iso2",
    b"iso3",
    b"iso4",
    b"iso5",
    b"iso6",
    b"mp41",
    b"mp42",
    b"avc1",
    b"hvc1",
    b"hev1",
    b"M4V ",
    b"M4A ",
    b"M4B ",
    b"M4P ",
    b"f4v ",
    b"dash",
    b"msnv",
    b"3gp4",
    b"3gp5",
    b"3gp6",
}


class UploadValidationError(Exception):
    """Raised when an uploaded file fails validation."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class DuplicateVideoError(Exception):
    """Raised when uploaded video content already exists in the archive."""

    def __init__(self, message: str = "This video has already been uploaded") -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class UploadResult:
    """Metadata for a successfully archived journal video."""

    day: int
    filename: str
    size_bytes: int
    sha256: str
    queue_id: str | None = None
    idempotent_replay: bool = False


def _is_printable_ascii(data: bytes) -> bool:
    return all(0x20 <= byte <= 0x7E for byte in data)


def _validate_ftyp_prefix(header: bytes, max_upload_bytes: int) -> int:
    """Validate the ISO BMFF `ftyp` header prefix and return its declared box size."""
    if len(header) < 16:
        raise UploadValidationError("Invalid MP4 file signature", status_code=415)

    box_size = int.from_bytes(header[0:4], "big")
    box_type = header[4:8]
    major_brand = header[8:12]

    if box_type != b"ftyp":
        raise UploadValidationError("Invalid MP4 file signature", status_code=415)

    if box_size < 16 or box_size > MAX_FTYP_BOX_SIZE or box_size > max_upload_bytes:
        raise UploadValidationError("Invalid MP4 file signature", status_code=415)

    if not _is_printable_ascii(major_brand):
        raise UploadValidationError("Invalid MP4 file signature", status_code=415)

    return box_size


def _validate_ftyp_complete(header: bytes, box_size: int, total_size: int) -> None:
    """Validate the complete `ftyp` box against the final uploaded file size."""
    if total_size < box_size:
        raise UploadValidationError("Invalid MP4 file signature", status_code=415)

    major_brand = header[8:12]
    compatible_region = header[16:box_size]
    compatible_brands = {
        compatible_region[i : i + 4]
        for i in range(0, len(compatible_region) - (len(compatible_region) % 4), 4)
    }

    if major_brand == b"qt  " and not (compatible_brands & _MP4_COMPATIBLE_BRANDS):
        raise UploadValidationError("Invalid MP4 file signature", status_code=415)


def _compute_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


class UploadService:
    """Coordinates upload validation, deduplication, staging, and atomic archiving."""

    def __init__(self, archive_manager: ArchiveManager, max_upload_bytes: int) -> None:
        self.archive_manager = archive_manager
        self.max_upload_bytes = max_upload_bytes

    def validate_client_metadata(self, file_storage: FileStorage | None) -> str:
        """Validate multipart presence and extension; return sanitized basename."""
        if file_storage is None or not file_storage.filename or not file_storage.filename.strip():
            raise UploadValidationError("No video file provided", status_code=400)

        # Normalize path separators before checking suffix; client filename is never used for storage.
        safe_name = PurePosixPath(file_storage.filename.replace("\\", "/")).name
        if not safe_name or Path(safe_name).suffix.lower() != ".mp4":
            raise UploadValidationError("Only .mp4 video files are allowed", status_code=400)
        return safe_name

    def process_upload(
        self,
        file_storage: FileStorage | None,
        requested_day: int | None = None,
        recording_date: str | None = None,
        queue_id: str | None = None,
    ) -> UploadResult:
        """Validate, stage, deduplicate, and atomically commit an uploaded MP4."""
        logger.info("event=upload_started requested_day=%s has_queue_id=%s", requested_day, bool(queue_id))

        staging_path: Path | None = None
        committed = False

        try:
            if requested_day is not None and (
                isinstance(requested_day, bool)
                or not isinstance(requested_day, int)
                or requested_day < MIN_JOURNAL_DAY
                or requested_day > MAX_JOURNAL_DAY
            ):
                raise UploadValidationError(
                    f"journal_day must be an integer between {MIN_JOURNAL_DAY} and {MAX_JOURNAL_DAY}",
                    status_code=400,
                )

            original_filename = self.validate_client_metadata(file_storage)
            assert file_storage is not None

            stream: BinaryIO = file_storage.stream
            first_chunk = stream.read(INITIAL_HEADER_READ)
            if not first_chunk:
                raise UploadValidationError("Uploaded file is empty", status_code=400)

            if len(first_chunk) > self.max_upload_bytes:
                raise UploadValidationError(
                    "Uploaded file exceeds the maximum allowed size",
                    status_code=413,
                )

            box_size = _validate_ftyp_prefix(first_chunk, self.max_upload_bytes)
            self.archive_manager.ensure_archive_exists()

            total_bytes = len(first_chunk)
            hasher = hashlib.sha256()
            hasher.update(first_chunk)
            header_sample = first_chunk[:MAX_FTYP_BOX_SIZE]

            fd, tmp_name = tempfile.mkstemp(
                prefix=".__journal_sync_staging_",
                suffix=".tmp",
                dir=self.archive_manager.archive_dir,
            )
            staging_path = Path(tmp_name)
            try:
                staging_handle = os.fdopen(fd, "wb")
            except Exception:
                os.close(fd)
                raise

            with staging_handle as staging_file:
                staging_file.write(first_chunk)

                while True:
                    chunk = stream.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > self.max_upload_bytes:
                        raise UploadValidationError(
                            "Uploaded file exceeds the maximum allowed size",
                            status_code=413,
                        )
                    if len(header_sample) < MAX_FTYP_BOX_SIZE:
                        needed = MAX_FTYP_BOX_SIZE - len(header_sample)
                        header_sample += chunk[:needed]
                    hasher.update(chunk)
                    staging_file.write(chunk)

                staging_file.flush()
                os.fsync(staging_file.fileno())

            staged_stat_size = staging_path.stat().st_size
            if staged_stat_size != total_bytes or staged_stat_size == 0:
                raise ArchiveError("Staged file size verification failed.")

            _validate_ftyp_complete(header_sample, box_size, total_bytes)
            logger.info("event=validation_passed size_bytes=%d", total_bytes)

            sha256_hex = hasher.hexdigest()

            # Keep idempotency lookup, duplicate check, destination reservation, and
            # atomic commit under the same single-process archive lock.
            with self.archive_manager.lock():
                history_manager = HistoryManager(self.archive_manager)
                if queue_id is not None:
                    existing_entry = history_manager.find_by_queue_id_unlocked(queue_id)
                    if existing_entry is not None:
                        existing_sha = existing_entry.get("sha256")
                        if existing_sha and existing_sha != sha256_hex:
                            raise UploadValidationError(
                                "queue_id was already committed for a different video",
                                status_code=409,
                            )
                        logger.info(
                            "event=upload_idempotent_replay day=%d filename=%s",
                            existing_entry["journal_day"],
                            existing_entry["saved_filename"],
                        )
                        return UploadResult(
                            day=int(existing_entry["journal_day"]),
                            filename=str(existing_entry["saved_filename"]),
                            size_bytes=int(existing_entry["file_size_bytes"]),
                            sha256=str(existing_sha or sha256_hex),
                            queue_id=queue_id,
                            idempotent_replay=True,
                        )

                duplicate_file = self._find_duplicate(total_bytes, sha256_hex)
                if duplicate_file is not None:
                    logger.warning(
                        "event=duplicate_detected sha256=%s matched=%s",
                        sha256_hex,
                        duplicate_file.name,
                    )
                    raise DuplicateVideoError()

                day, destination = self.archive_manager.reserve_destination(
                    requested_day=requested_day
                )
                logger.info("event=filename_assigned day=%d filename=%s", day, destination.name)

                os.replace(staging_path, destination)
                committed = True

                # Persist history metadata under the same archive lock. If metadata
                # persistence fails after the video is safely committed, log and allow
                # reconciliation on the next history read to recover the entry.
                try:
                    history_manager.record_upload_unlocked(
                        journal_day=day,
                        saved_filename=destination.name,
                        original_filename=original_filename,
                        recording_date=recording_date,
                        file_size_bytes=total_bytes,
                        sha256=sha256_hex,
                        queue_id=queue_id,
                    )
                except Exception as history_err:
                    logger.error(
                        "event=history_update_failed day=%d error=%s",
                        day,
                        type(history_err).__name__,
                    )

            logger.info(
                "event=upload_completed day=%d filename=%s size_bytes=%d sha256=%s",
                day,
                destination.name,
                total_bytes,
                sha256_hex,
            )

            return UploadResult(
                day=day,
                filename=destination.name,
                size_bytes=total_bytes,
                sha256=sha256_hex,
                queue_id=queue_id,
                idempotent_replay=False,
            )
        except UploadValidationError as exc:
            logger.warning("event=validation_failed reason=%s", exc.message)
            raise
        except (DuplicateVideoError, FileCollisionError):
            raise
        except Exception as exc:
            logger.exception("event=upload_failed error=%s", type(exc).__name__)
            raise
        finally:
            if not committed and staging_path is not None:
                try:
                    staging_path.unlink(missing_ok=True)
                except OSError as cleanup_err:
                    logger.error(
                        "event=staging_cleanup_failed error=%s",
                        type(cleanup_err).__name__,
                    )

    def _find_duplicate(self, size_bytes: int, sha256_hex: str) -> Path | None:
        """Check existing archive MP4s for matching byte size and SHA-256 digest."""
        for existing in self.archive_manager.list_archived_mp4s():
            if existing.stat().st_size != size_bytes:
                continue
            if _compute_file_sha256(existing) == sha256_hex:
                return existing
        return None
