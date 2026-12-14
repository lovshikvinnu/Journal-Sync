"""Local Development CA and SAN TLS certificate generator for Journal Sync.

Usage:
    python -m backend.certs
    python -m backend.certs --lan-ip 192.168.1.12 --out-dir certs
"""

from __future__ import annotations

import argparse
import ipaddress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from backend.config import BASE_DIR
from backend.network import detect_lan_ipv4

DEFAULT_CERT_DIR = BASE_DIR / "certs"
MAX_LEAF_VALIDITY_DAYS = 397


@dataclass(frozen=True)
class GeneratedCertificates:
    """Paths and metadata for generated local CA and server TLS certificates."""

    ca_cert_path: Path
    ca_key_path: Path
    server_cert_path: Path
    server_key_path: Path
    san_ips: tuple[str, ...]
    san_dns: tuple[str, ...]


def _generate_rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _write_private_key(path: Path, key: rsa.RSAPrivateKey) -> None:
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    path.write_bytes(pem)


def _write_certificate(path: Path, cert: x509.Certificate) -> None:
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def _create_ca(
    ca_cert_path: Path, ca_key_path: Path, ca_days: int = 3650
) -> tuple[x509.Certificate, rsa.RSAPrivateKey]:
    ca_key = _generate_rsa_key()
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Journal Sync"),
            x509.NameAttribute(NameOID.COMMON_NAME, "Journal Sync Local Dev CA"),
        ]
    )
    now = datetime.now(timezone.utc)
    ski = x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key())

    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=ca_days))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(ski, critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(private_key=ca_key, algorithm=hashes.SHA256())
    )

    _write_private_key(ca_key_path, ca_key)
    _write_certificate(ca_cert_path, ca_cert)
    return ca_cert, ca_key


def _load_existing_ca(
    ca_cert_path: Path, ca_key_path: Path
) -> tuple[x509.Certificate, rsa.RSAPrivateKey]:
    cert = x509.load_pem_x509_certificate(ca_cert_path.read_bytes())
    key = serialization.load_pem_private_key(ca_key_path.read_bytes(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError("Existing CA private key must be an RSA key.")
    return cert, key


def generate_local_certificates(
    out_dir: Path | str = DEFAULT_CERT_DIR,
    lan_ip: str | None = None,
    extra_dns: tuple[str, ...] = (),
    leaf_days: int = 365,
    regenerate_ca: bool = False,
) -> GeneratedCertificates:
    """Create or reuse a local CA and issue a SAN leaf certificate for localhost + LAN IP."""
    if leaf_days < 1 or leaf_days > MAX_LEAF_VALIDITY_DAYS:
        raise ValueError(
            f"leaf_days must be between 1 and {MAX_LEAF_VALIDITY_DAYS} for browser trust."
        )

    cert_dir = Path(out_dir).resolve()
    cert_dir.mkdir(parents=True, exist_ok=True)

    ca_cert_path = cert_dir / "journal-sync-ca.crt"
    ca_key_path = cert_dir / "journal-sync-ca.key"
    server_cert_path = cert_dir / "server.crt"
    server_key_path = cert_dir / "server.key"

    if regenerate_ca or not (ca_cert_path.exists() and ca_key_path.exists()):
        ca_cert, ca_key = _create_ca(ca_cert_path, ca_key_path)
    else:
        ca_cert, ca_key = _load_existing_ca(ca_cert_path, ca_key_path)

    san_ip_list: list[str] = ["127.0.0.1"]
    if lan_ip and lan_ip not in san_ip_list:
        ipaddress.ip_address(lan_ip)
        san_ip_list.append(lan_ip)

    san_dns_list: list[str] = ["localhost"]
    for dns_name in extra_dns:
        cleaned = dns_name.strip()
        if cleaned and cleaned not in san_dns_list:
            san_dns_list.append(cleaned)

    san_entries: list[x509.GeneralName] = [
        x509.IPAddress(ipaddress.ip_address(ip_str)) for ip_str in san_ip_list
    ] + [x509.DNSName(dns) for dns in san_dns_list]

    server_key = _generate_rsa_key()
    common_name = lan_ip if lan_ip else "localhost"
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Journal Sync"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )

    now = datetime.now(timezone.utc)
    ca_ski = ca_cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
    server_ski = x509.SubjectKeyIdentifier.from_public_key(server_key.public_key())

    server_cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=leaf_days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(server_ski, critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ca_ski),
            critical=False,
        )
        .sign(private_key=ca_key, algorithm=hashes.SHA256())
    )

    _write_private_key(server_key_path, server_key)
    _write_certificate(server_cert_path, server_cert)

    return GeneratedCertificates(
        ca_cert_path=ca_cert_path,
        ca_key_path=ca_key_path,
        server_cert_path=server_cert_path,
        server_key_path=server_key_path,
        san_ips=tuple(san_ip_list),
        san_dns=tuple(san_dns_list),
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate a local Development CA and LAN-SAN TLS certificate."
    )
    parser.add_argument(
        "--lan-ip",
        default=None,
        help="LAN IPv4 address to include in SAN (defaults to auto-detected LAN IP).",
    )
    parser.add_argument(
        "--out-dir",
        default=str(DEFAULT_CERT_DIR),
        help="Output directory for generated certificates (default: ./certs).",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=365,
        help="Leaf certificate validity in days (1-397, default: 365).",
    )
    parser.add_argument(
        "--regenerate-ca",
        action="store_true",
        help="Force regeneration of the local CA (requires reinstalling CA on Android).",
    )
    args = parser.parse_args()

    lan_ip = args.lan_ip or detect_lan_ipv4()
    result = generate_local_certificates(
        out_dir=args.out_dir,
        lan_ip=lan_ip,
        leaf_days=args.days,
        regenerate_ca=args.regenerate_ca,
    )

    print("Generated Journal Sync local HTTPS certificates:")
    print(f"  CA Certificate (install on Android): {result.ca_cert_path}")
    print(f"  Server Certificate (JOURNAL_SYNC_SSL_CERT): {result.server_cert_path}")
    print(f"  Server Private Key (JOURNAL_SYNC_SSL_KEY):  {result.server_key_path}")
    print(f"  SAN IPs: {', '.join(result.san_ips)}")
    print(f"  SAN DNS: {', '.join(result.san_dns)}")
    print("Keep *.key files private on this Windows machine.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
