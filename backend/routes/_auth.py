"""Shared Bearer authentication and transport security helpers for API routes."""

from __future__ import annotations

import hmac
import logging

from flask import current_app, jsonify, request

from backend.network import is_loopback_host

logger = logging.getLogger("journal_sync.upload")


def is_authorized() -> bool:
    """Validate Authorization Bearer token in constant time; fail closed if unconfigured."""
    configured_token = current_app.config.get("UPLOAD_TOKEN")
    if not configured_token or not isinstance(configured_token, str):
        logger.warning("event=upload_rejected reason=upload_token_not_configured")
        return False

    auth_header = request.headers.get("Authorization")
    if not auth_header:
        return False

    parts = auth_header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False

    provided_token = parts[1]
    return hmac.compare_digest(
        provided_token.encode("utf-8"), configured_token.encode("utf-8")
    )


def enforce_transport_and_auth(event_prefix: str):
    """Require HTTPS for non-loopback requests and a valid Bearer token."""
    if (
        not request.is_secure
        and request.remote_addr
        and not is_loopback_host(request.remote_addr)
    ):
        logger.warning("event=%s reason=insecure_non_local_transport", event_prefix)
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "HTTPS is required for non-local requests",
                }
            ),
            403,
        )

    if not is_authorized():
        logger.warning("event=%s reason=unauthorized", event_prefix)
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    return None
