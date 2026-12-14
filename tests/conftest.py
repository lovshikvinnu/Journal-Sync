"""Shared fixtures and synthetic MP4 helpers for Journal Sync tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.app import create_app

TEST_TOKEN = "test-secret-upload-token-12345"


def make_synthetic_mp4(payload: bytes = b"synthetic-journal-video-data", brand: bytes = b"isom") -> bytes:
    """Build a minimal valid ISO BMFF MP4 payload with an `ftyp` box."""
    if len(brand) != 4:
        raise ValueError("Brand must be exactly 4 bytes")
    # 24-byte ftyp box: size(4) + 'ftyp'(4) + major_brand(4) + minor_version(4) + compatible(8)
    ftyp_box = (
        (24).to_bytes(4, "big")
        + b"ftyp"
        + brand
        + b"\x00\x00\x02\x00"
        + brand
        + b"mp41"
    )
    mdat_payload = payload
    mdat_box = (8 + len(mdat_payload)).to_bytes(4, "big") + b"mdat" + mdat_payload
    return ftyp_box + mdat_box


@pytest.fixture()
def archive_dir(tmp_path: Path) -> Path:
    """Create an isolated temporary archive directory for each test."""
    target = tmp_path / "archive"
    target.mkdir()
    return target


@pytest.fixture()
def app(archive_dir: Path):
    """Create a Flask test app backed by the temporary archive directory."""
    return create_app(
        config_overrides={
            "TESTING": True,
            "ARCHIVE_DIR": archive_dir,
            "UPLOAD_TOKEN": TEST_TOKEN,
            "MAX_UPLOAD_MB": 1,
        }
    )


@pytest.fixture()
def client(app):
    """Return a Flask test client."""
    return app.test_client()


@pytest.fixture()
def auth_headers() -> dict[str, str]:
    """Return valid Authorization Bearer headers."""
    return {"Authorization": f"Bearer {TEST_TOKEN}"}
