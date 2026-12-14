"""Centralized configuration for Journal Sync."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_positive_int(value: str | None, default: int) -> int:
    if value is None:
        return default
    parsed = int(value)
    if parsed <= 0:
        raise ValueError(f"Expected positive integer, got {parsed}")
    return parsed


DEFAULT_MAX_UPLOAD_MB = 2048
# Allowance for multipart/form-data boundaries and field headers so a video at
# exactly MAX_UPLOAD_MB is not rejected prematurely by Werkzeug's MAX_CONTENT_LENGTH.
MULTIPART_OVERHEAD_BYTES = 64 * 1024


def _parse_optional_path(value: str | None) -> Path | None:
    if value is None or not value.strip():
        return None
    return Path(value.strip())


def _env_settings() -> dict[str, Any]:
    max_upload_mb = _parse_positive_int(
        os.environ.get("JOURNAL_SYNC_MAX_UPLOAD_MB"), DEFAULT_MAX_UPLOAD_MB
    )
    ssl_cert_file = _parse_optional_path(os.environ.get("JOURNAL_SYNC_SSL_CERT"))
    ssl_key_file = _parse_optional_path(os.environ.get("JOURNAL_SYNC_SSL_KEY"))
    default_scheme = "https" if (ssl_cert_file and ssl_key_file) else "http"

    return {
        "APP_NAME": os.environ.get("JOURNAL_SYNC_APP_NAME", "Journal Sync"),
        "APP_VERSION": os.environ.get("JOURNAL_SYNC_VERSION", "0.2.0"),
        "HOST": os.environ.get("JOURNAL_SYNC_HOST", "127.0.0.1"),
        "PORT": _parse_positive_int(os.environ.get("JOURNAL_SYNC_PORT"), 5000),
        "DEBUG": _parse_bool(os.environ.get("JOURNAL_SYNC_DEBUG"), default=False),
        "FRONTEND_DIR": Path(
            os.environ.get("JOURNAL_SYNC_FRONTEND_DIR", str(BASE_DIR / "frontend"))
        ).resolve(),
        "ARCHIVE_DIR": Path(
            os.environ.get("JOURNAL_SYNC_ARCHIVE_DIR", r"C:\100 days")
        ),
        # No default upload token: authentication fails closed unless explicitly configured.
        "UPLOAD_TOKEN": os.environ.get("JOURNAL_SYNC_UPLOAD_TOKEN") or None,
        "MAX_UPLOAD_MB": max_upload_mb,
        "MULTIPART_OVERHEAD_BYTES": MULTIPART_OVERHEAD_BYTES,
        "MAX_CONTENT_LENGTH": max_upload_mb * 1024 * 1024 + MULTIPART_OVERHEAD_BYTES,
        "SSL_CERT_FILE": ssl_cert_file,
        "SSL_KEY_FILE": ssl_key_file,
        "TRUST_PROXY": _parse_bool(
            os.environ.get("JOURNAL_SYNC_TRUST_PROXY"), default=False
        ),
        # Set to "https" when running behind an HTTPS reverse proxy or TLS terminator.
        "PREFERRED_URL_SCHEME": os.environ.get(
            "JOURNAL_SYNC_URL_SCHEME", default_scheme
        ),
    }


class Config:
    """Base application configuration loaded from environment variables."""

    _defaults = _env_settings()

    APP_NAME: str = _defaults["APP_NAME"]
    APP_VERSION: str = _defaults["APP_VERSION"]
    HOST: str = _defaults["HOST"]
    PORT: int = _defaults["PORT"]
    DEBUG: bool = _defaults["DEBUG"]
    FRONTEND_DIR: Path = _defaults["FRONTEND_DIR"]
    ARCHIVE_DIR: Path = _defaults["ARCHIVE_DIR"]
    UPLOAD_TOKEN: str | None = _defaults["UPLOAD_TOKEN"]
    MAX_UPLOAD_MB: int = _defaults["MAX_UPLOAD_MB"]
    MULTIPART_OVERHEAD_BYTES: int = _defaults["MULTIPART_OVERHEAD_BYTES"]
    MAX_CONTENT_LENGTH: int = _defaults["MAX_CONTENT_LENGTH"]
    SSL_CERT_FILE: Path | None = _defaults["SSL_CERT_FILE"]
    SSL_KEY_FILE: Path | None = _defaults["SSL_KEY_FILE"]
    TRUST_PROXY: bool = _defaults["TRUST_PROXY"]
    PREFERRED_URL_SCHEME: str = _defaults["PREFERRED_URL_SCHEME"]

    @classmethod
    def from_env(cls) -> type["Config"]:
        """Build a fresh Config subclass reflecting current environment variables."""
        return type("EnvConfig", (cls,), _env_settings())
