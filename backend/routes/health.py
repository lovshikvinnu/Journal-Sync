"""Health check endpoint for Journal Sync."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify

health_bp = Blueprint("health", __name__, url_prefix="/api")


@health_bp.get("/health")
def get_health():
    """Return service health metadata for connection status checks."""
    return (
        jsonify(
            {
                "application": current_app.config["APP_NAME"],
                "status": "ok",
                "version": current_app.config["APP_VERSION"],
                "max_upload_mb": int(current_app.config["MAX_UPLOAD_MB"]),
            }
        ),
        200,
    )
