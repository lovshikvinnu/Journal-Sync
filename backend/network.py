"""Local network discovery and TLS context helpers for Journal Sync."""

from __future__ import annotations

import ipaddress
import socket
import ssl
from pathlib import Path

_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def is_loopback_host(host: str | None) -> bool:
    """Return True if ``host`` refers strictly to the local loopback interface."""
    if not host:
        return False
    normalized = host.strip().lower()
    if normalized in _LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _is_usable_lan_ipv4(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return (
        addr.version == 4
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_unspecified
        and not addr.is_multicast
    )


def detect_lan_ipv4() -> str | None:
    """Detect the active local-network IPv4 address without sending network traffic.

    Uses the OS routing table via an unconnected-style UDP socket ``connect``
    against a non-routed documentation/private address, falling back to local
    hostname resolution if no default route is active.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        candidate = sock.getsockname()[0]
        if _is_usable_lan_ipv4(candidate):
            return candidate
    except OSError:
        pass
    finally:
        sock.close()

    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return None

    candidates = [info[4][0] for info in infos if _is_usable_lan_ipv4(info[4][0])]
    if not candidates:
        return None

    for candidate in candidates:
        if ipaddress.ip_address(candidate).is_private:
            return candidate
    return candidates[0]


def build_ssl_context(cert_path: Path, key_path: Path) -> ssl.SSLContext:
    """Build a TLS 1.2+ server SSLContext from certificate and private key files."""
    resolved_cert = Path(cert_path).resolve()
    resolved_key = Path(key_path).resolve()

    if not resolved_cert.is_file():
        raise FileNotFoundError(f"TLS certificate file not found: {resolved_cert}")
    if not resolved_key.is_file():
        raise FileNotFoundError(f"TLS private key file not found: {resolved_key}")

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=str(resolved_cert), keyfile=str(resolved_key))
    return context
