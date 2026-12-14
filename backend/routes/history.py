"""Authenticated 100-day journal history API routes."""

from __future__ import annotations

import re
from datetime import date

from flask import Blueprint, current_app, jsonify, request

from backend.routes._auth import enforce_transport_and_auth
from backend.services.archive_manager import (
    MAX_JOURNAL_DAY,
    MIN_JOURNAL_DAY,
    ArchiveError,
    ArchiveManager,
)
from backend.services.history_manager import (
    HistoryEntryNotFoundError,
    HistoryManager,
    HistoryValidationError,
)

history_bp = Blueprint("history", __name__, url_prefix="/api")

_ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_iso_date(raw_value: str | None) -> str | None:
    """Validate an optional YYYY-MM-DD calendar date string."""
    if raw_value is None:
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        return None
    if not _ISO_DATE_PATTERN.fullmatch(cleaned):
        raise HistoryValidationError("recording_date must be a valid YYYY-MM-DD date")
    try:
        date.fromisoformat(cleaned)
    except ValueError as exc:
        raise HistoryValidationError(
            "recording_date must be a valid YYYY-MM-DD date"
        ) from exc
    return cleaned


@history_bp.get("/history")
def get_history():
    """Return 100-day progress stats, per-day metadata, and chronological timeline."""
    auth_error = enforce_transport_and_auth("history_rejected")
    if auth_error is not None:
        return auth_error

    archive_manager = ArchiveManager(current_app.config["ARCHIVE_DIR"])
    history_manager = HistoryManager(archive_manager)

    try:
        summary = history_manager.get_history_summary()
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

    return jsonify(summary), 200


@history_bp.patch("/history/<int:day>")
def update_history_entry(day: int):
    """Explicitly update an existing archived day's entry_type or recording_date."""
    auth_error = enforce_transport_and_auth("history_update_rejected")
    if auth_error is not None:
        return auth_error

    if day < MIN_JOURNAL_DAY or day > MAX_JOURNAL_DAY:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": f"day must be between {MIN_JOURNAL_DAY} and {MAX_JOURNAL_DAY}",
                }
            ),
            400,
        )

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "JSON object payload is required",
                }
            ),
            400,
        )

    entry_type = payload.get("entry_type") if "entry_type" in payload else None
    update_recording_date = "recording_date" in payload
    raw_recording_date = payload.get("recording_date")

    try:
        if entry_type is not None and not isinstance(entry_type, str):
            raise HistoryValidationError("entry_type must be a string")
        if update_recording_date and raw_recording_date is not None and not isinstance(
            raw_recording_date, str
        ):
            raise HistoryValidationError("recording_date must be a YYYY-MM-DD string or null")
        validated_date = (
            validate_iso_date(raw_recording_date) if update_recording_date else None
        )

        archive_manager = ArchiveManager(current_app.config["ARCHIVE_DIR"])
        history_manager = HistoryManager(archive_manager)
        updated = history_manager.update_entry(
            day,
            entry_type=entry_type,
            recording_date=validated_date,
            update_recording_date=update_recording_date,
        )
    except HistoryValidationError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    except HistoryEntryNotFoundError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404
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

    return jsonify({"status": "ok", "entry": updated}), 200
