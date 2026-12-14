"""Authenticated MP4 upload API route."""

from __future__ import annotations

import logging
import re

from flask import Blueprint, current_app, jsonify, request
from werkzeug.exceptions import ClientDisconnected, RequestEntityTooLarge

from backend.routes._auth import enforce_transport_and_auth
from backend.routes.history import validate_iso_date
from backend.services.archive_manager import (
    MAX_JOURNAL_DAY,
    MIN_JOURNAL_DAY,
    ArchiveError,
    ArchiveManager,
    FileCollisionError,
)
from backend.services.history_manager import HistoryManager, HistoryValidationError
from backend.services.upload_service import (
    DuplicateVideoError,
    UploadService,
    UploadValidationError,
)

upload_bp = Blueprint("upload", __name__, url_prefix="/api")

logger = logging.getLogger("journal_sync.upload")
_STRICT_INT_PATTERN = re.compile(r"^[+-]?\d+$")
_QUEUE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{7,63}$")


def _validate_queue_id(raw_queue_id: str | None) -> str | None:
    if raw_queue_id is None:
        return None
    cleaned = raw_queue_id.strip()
    if not cleaned:
        return None
    if not _QUEUE_ID_PATTERN.fullmatch(cleaned):
        raise UploadValidationError("Invalid queue_id format", status_code=400)
    return cleaned


def _parse_requested_day() -> int | None:
    """Parse and validate optional ``journal_day`` form field."""
    if "journal_day" not in request.form:
        return None

    raw_day = request.form.get("journal_day", "").strip()
    if not _STRICT_INT_PATTERN.fullmatch(raw_day):
        raise UploadValidationError(
            f"journal_day must be an integer between {MIN_JOURNAL_DAY} and {MAX_JOURNAL_DAY}",
            status_code=400,
        )

    day_value = int(raw_day)
    if day_value < MIN_JOURNAL_DAY or day_value > MAX_JOURNAL_DAY:
        raise UploadValidationError(
            f"journal_day must be an integer between {MIN_JOURNAL_DAY} and {MAX_JOURNAL_DAY}",
            status_code=400,
        )

    return day_value


@upload_bp.get("/archive/next")
def get_next_archive_slot():
    """Verify Bearer auth and return projected next day and available days."""
    auth_error = enforce_transport_and_auth("archive_status_rejected")
    if auth_error is not None:
        return auth_error

    archive_manager = ArchiveManager(current_app.config["ARCHIVE_DIR"])
    try:
        next_day = archive_manager.get_next_day()
        available_days = archive_manager.get_available_days()
    except ArchiveError:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Archive storage is currently unavailable",
                }
            ),
            500,
        )

    return (
        jsonify(
            {
                "status": "ok",
                "next_day": next_day,
                "next_filename": f"Day{next_day}.mp4",
                "available_days": available_days,
                "min_day": MIN_JOURNAL_DAY,
                "max_day": MAX_JOURNAL_DAY,
                "max_upload_mb": int(current_app.config["MAX_UPLOAD_MB"]),
            }
        ),
        200,
    )


@upload_bp.get("/upload/status/<queue_id>")
def get_upload_status_by_queue_id(queue_id: str):
    """Query whether a queued upload ID has already been committed to the archive."""
    auth_error = enforce_transport_and_auth("upload_status_rejected")
    if auth_error is not None:
        return auth_error

    try:
        validated_id = _validate_queue_id(queue_id)
        if validated_id is None:
            raise UploadValidationError("Invalid queue_id format", status_code=400)
    except UploadValidationError as exc:
        return jsonify({"status": "error", "message": exc.message}), exc.status_code

    archive_manager = ArchiveManager(current_app.config["ARCHIVE_DIR"])
    history_manager = HistoryManager(archive_manager)
    try:
        entry = history_manager.find_by_queue_id(validated_id)
    except ArchiveError:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Archive storage is currently unavailable",
                }
            ),
            500,
        )

    if entry is None:
        return jsonify({"status": "not_found", "queue_id": validated_id}), 200

    return (
        jsonify(
            {
                "status": "committed",
                "queue_id": validated_id,
                "data": {
                    "day": entry["journal_day"],
                    "filename": entry["saved_filename"],
                    "size_bytes": entry["file_size_bytes"],
                    "sha256": entry.get("sha256"),
                    "recording_date": entry.get("recording_date"),
                    "uploaded_at": entry.get("uploaded_at"),
                },
            }
        ),
        200,
    )


@upload_bp.post("/upload")
def upload_video():
    """Receive, validate, deduplicate, and archive an uploaded MP4 journal video."""
    auth_error = enforce_transport_and_auth("upload_rejected")
    if auth_error is not None:
        return auth_error

    content_type = request.content_type or ""
    if "multipart/form-data" not in content_type.lower():
        logger.warning("event=validation_failed reason=invalid_content_type")
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Content-Type must be multipart/form-data",
                }
            ),
            400,
        )

    try:
        file_storage = request.files.get("video")
    except RequestEntityTooLarge:
        logger.warning("event=validation_failed reason=payload_too_large")
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Uploaded file exceeds the maximum allowed size",
                }
            ),
            413,
        )
    except ClientDisconnected:
        logger.warning("event=upload_failed reason=client_disconnected")
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Upload stream was interrupted before completion",
                }
            ),
            400,
        )
    except Exception as exc:
        logger.exception("event=upload_failed error=%s", type(exc).__name__)
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Failed to parse uploaded multipart payload",
                }
            ),
            400,
        )

    if file_storage is None:
        logger.warning("event=validation_failed reason=missing_video_field")
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Missing required 'video' file field",
                }
            ),
            400,
        )

    archive_dir = current_app.config["ARCHIVE_DIR"]
    max_upload_bytes = int(current_app.config["MAX_UPLOAD_MB"]) * 1024 * 1024

    archive_manager = ArchiveManager(archive_dir)
    upload_service = UploadService(archive_manager, max_upload_bytes=max_upload_bytes)

    try:
        requested_day = _parse_requested_day()
        queue_id = _validate_queue_id(request.form.get("queue_id"))
        raw_recording_date = request.form.get("recording_date")
        try:
            recording_date = validate_iso_date(raw_recording_date)
        except HistoryValidationError as exc:
            raise UploadValidationError(str(exc), status_code=400) from exc

        result = upload_service.process_upload(
            file_storage,
            requested_day=requested_day,
            recording_date=recording_date,
            queue_id=queue_id,
        )
    except UploadValidationError as exc:
        logger.warning("event=validation_failed reason=%s", exc.message)
        return jsonify({"status": "error", "message": exc.message}), exc.status_code
    except FileCollisionError as exc:
        logger.warning("event=day_collision reason=%s", str(exc))
        return (
            jsonify(
                {
                    "status": "error",
                    "error_code": "DAY_OCCUPIED",
                    "message": str(exc),
                }
            ),
            409,
        )
    except DuplicateVideoError as exc:
        return jsonify({"status": "error", "message": exc.message}), 409
    except ArchiveError:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Archive storage is currently unavailable",
                }
            ),
            500,
        )
    except Exception:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Failed to process uploaded video",
                }
            ),
            500,
        )

    response_data: dict[str, object] = {
        "day": result.day,
        "filename": result.filename,
        "size_bytes": result.size_bytes,
        "sha256": result.sha256,
    }
    if result.queue_id is not None:
        response_data["queue_id"] = result.queue_id

    status_code = 200 if result.idempotent_replay else 201
    return (
        jsonify(
            {
                "status": "success",
                "message": "Journal video uploaded successfully",
                "data": response_data,
            }
        ),
        status_code,
    )
