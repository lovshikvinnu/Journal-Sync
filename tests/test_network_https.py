"""Tests for LAN configuration, local CA/SAN certificates, TLS enforcement, and PWA safety."""

from __future__ import annotations

import io
import ipaddress
import ssl
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID

from backend.app import create_app
from backend.certs import generate_local_certificates
from backend.config import BASE_DIR
from backend.network import build_ssl_context, detect_lan_ipv4, is_loopback_host
from run import resolve_server_settings
from tests.conftest import TEST_TOKEN, make_synthetic_mp4


def test_default_network_config_stays_localhost(archive_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "JOURNAL_SYNC_HOST",
        "JOURNAL_SYNC_PORT",
        "JOURNAL_SYNC_SSL_CERT",
        "JOURNAL_SYNC_SSL_KEY",
        "JOURNAL_SYNC_TRUST_PROXY",
    ):
        monkeypatch.delenv(var, raising=False)

    app = create_app(config_overrides={"TESTING": True, "ARCHIVE_DIR": archive_dir})
    assert app.config["HOST"] == "127.0.0.1"
    assert app.config["PORT"] == 5000
    assert app.config["SSL_CERT_FILE"] is None
    assert app.config["SSL_KEY_FILE"] is None
    assert app.config["TRUST_PROXY"] is False
    assert app.config["PREFERRED_URL_SCHEME"] == "http"


def test_is_loopback_host_and_lan_detection() -> None:
    assert is_loopback_host("127.0.0.1") is True
    assert is_loopback_host("::1") is True
    assert is_loopback_host("localhost") is True
    assert is_loopback_host("0.0.0.0") is False
    assert is_loopback_host("192.168.1.12") is False

    detected = detect_lan_ipv4()
    if detected is not None:
        addr = ipaddress.ip_address(detected)
        assert addr.version == 4
        assert not addr.is_loopback


def test_generate_local_certificates_has_android_compatible_extensions(tmp_path: Path) -> None:
    lan_ip = "192.168.1.42"
    generated = generate_local_certificates(out_dir=tmp_path, lan_ip=lan_ip)

    assert generated.ca_cert_path.is_file()
    assert generated.ca_key_path.is_file()
    assert generated.server_cert_path.is_file()
    assert generated.server_key_path.is_file()

    ca_cert = x509.load_pem_x509_certificate(generated.ca_cert_path.read_bytes())
    ca_bc = ca_cert.extensions.get_extension_for_class(x509.BasicConstraints)
    assert ca_bc.critical is True
    assert ca_bc.value.ca is True
    ca_ku = ca_cert.extensions.get_extension_for_class(x509.KeyUsage)
    assert ca_ku.critical is True
    assert ca_ku.value.key_cert_sign is True

    leaf_cert = x509.load_pem_x509_certificate(generated.server_cert_path.read_bytes())
    leaf_bc = leaf_cert.extensions.get_extension_for_class(x509.BasicConstraints)
    assert leaf_bc.critical is True
    assert leaf_bc.value.ca is False
    leaf_eku = leaf_cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage)
    assert ExtendedKeyUsageOID.SERVER_AUTH in leaf_eku.value

    san = leaf_cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    san_ips = {str(ip) for ip in san.get_values_for_type(x509.IPAddress)}
    san_dns = set(san.get_values_for_type(x509.DNSName))
    assert {"127.0.0.1", lan_ip}.issubset(san_ips)
    assert "localhost" in san_dns
    assert (leaf_cert.not_valid_after_utc - leaf_cert.not_valid_before_utc).days <= 398

    # Re-issuing for a new LAN IP reuses the existing CA so Android keeps trusting it.
    ca_serial_before = ca_cert.serial_number
    regenerated = generate_local_certificates(out_dir=tmp_path, lan_ip="192.168.1.99")
    ca_serial_after = x509.load_pem_x509_certificate(
        regenerated.ca_cert_path.read_bytes()
    ).serial_number
    assert ca_serial_before == ca_serial_after


def test_build_ssl_context_loads_generated_cert(tmp_path: Path) -> None:
    generated = generate_local_certificates(out_dir=tmp_path, lan_ip="192.168.1.50")
    ctx = build_ssl_context(generated.server_cert_path, generated.server_key_path)
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2


def test_run_refuses_plain_http_on_lan(archive_dir: Path, tmp_path: Path) -> None:
    lan_plain_app = create_app(
        config_overrides={
            "TESTING": True,
            "ARCHIVE_DIR": archive_dir,
            "HOST": "0.0.0.0",
            "SSL_CERT_FILE": None,
            "SSL_KEY_FILE": None,
            "TRUST_PROXY": False,
        }
    )
    with pytest.raises(RuntimeError, match="Refusing to bind plain HTTP"):
        resolve_server_settings(lan_plain_app.config)

    generated = generate_local_certificates(out_dir=tmp_path, lan_ip="192.168.1.50")
    lan_tls_app = create_app(
        config_overrides={
            "TESTING": True,
            "ARCHIVE_DIR": archive_dir,
            "HOST": "0.0.0.0",
            "SSL_CERT_FILE": generated.server_cert_path,
            "SSL_KEY_FILE": generated.server_key_path,
        }
    )
    host, port, _debug, ssl_ctx = resolve_server_settings(lan_tls_app.config)
    assert host == "0.0.0.0"
    assert port == 5000
    assert isinstance(ssl_ctx, ssl.SSLContext)


def test_non_local_plain_http_upload_rejected_and_https_enforced(
    client, archive_dir: Path
) -> None:
    video_bytes = make_synthetic_mp4(b"lan-security-check")

    # Plain HTTP from non-loopback LAN peer -> 403
    insecure_resp = client.post(
        "/api/upload",
        environ_base={"REMOTE_ADDR": "192.168.1.88"},
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
        data={"video": (io.BytesIO(video_bytes), "clip.mp4")},
        content_type="multipart/form-data",
    )
    assert insecure_resp.status_code == 403
    assert list(archive_dir.iterdir()) == []

    # HTTPS from non-loopback LAN peer without auth -> 401
    unauth_https_resp = client.post(
        "/api/upload",
        base_url="https://192.168.1.12:5000",
        environ_base={"REMOTE_ADDR": "192.168.1.88"},
        data={"video": (io.BytesIO(video_bytes), "clip.mp4")},
        content_type="multipart/form-data",
    )
    assert unauth_https_resp.status_code == 401

    # HTTPS from non-loopback LAN peer with valid Bearer token -> 201
    auth_https_resp = client.post(
        "/api/upload",
        base_url="https://192.168.1.12:5000",
        environ_base={"REMOTE_ADDR": "192.168.1.88"},
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
        data={"video": (io.BytesIO(video_bytes), "clip.mp4")},
        content_type="multipart/form-data",
    )
    assert auth_https_resp.status_code == 201


def test_proxy_fix_ignores_spoofed_forwarded_proto_from_non_loopback(
    archive_dir: Path,
) -> None:
    proxied_app = create_app(
        config_overrides={
            "TESTING": True,
            "ARCHIVE_DIR": archive_dir,
            "UPLOAD_TOKEN": TEST_TOKEN,
            "TRUST_PROXY": True,
        }
    )
    test_client = proxied_app.test_client()
    video_bytes = make_synthetic_mp4(b"spoofed-proxy-header")

    # Direct LAN client trying to spoof X-Forwarded-Proto: https must still be rejected (403).
    spoofed_resp = test_client.post(
        "/api/upload",
        environ_base={"REMOTE_ADDR": "192.168.1.77"},
        headers={
            "Authorization": f"Bearer {TEST_TOKEN}",
            "X-Forwarded-Proto": "https",
        },
        data={"video": (io.BytesIO(video_bytes), "clip.mp4")},
        content_type="multipart/form-data",
    )
    assert spoofed_resp.status_code == 403

    # Local reverse proxy on 127.0.0.1 forwarding X-Forwarded-Proto: https is trusted (201).
    trusted_resp = test_client.post(
        "/api/upload",
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
        headers={
            "Authorization": f"Bearer {TEST_TOKEN}",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-For": "192.168.1.77",
        },
        data={"video": (io.BytesIO(video_bytes), "clip.mp4")},
        content_type="multipart/form-data",
    )
    assert trusted_resp.status_code == 201


def test_static_routes_never_expose_certs_or_backend_and_pwa_assets_have_no_mixed_content(
    client,
) -> None:
    for forbidden in (
        "/certs/server.key",
        "/certs/journal-sync-ca.key",
        "/../certs/server.key",
        "/backend/config.py",
        "/../backend/config.py",
        "/run.py",
        "/AUTH_KEY.txt",
        "/../AUTH_KEY.txt",
    ):
        assert client.get(forbidden).status_code == 404

    gitignore_lines = [
        line.strip()
        for line in (BASE_DIR / ".gitignore").read_text(encoding="utf-8").splitlines()
    ]
    assert "AUTH_KEY.txt" in gitignore_lines

    for asset in ("/", "/manifest.json", "/sw.js", "/js/app.js", "/css/style.css"):
        resp = client.get(asset)
        assert resp.status_code == 200
        text = resp.get_data(as_text=True)
        assert "http://" not in text
