"""Self-signed local HTTPS certificate manager for LAN/PWA control-plane use."""
from __future__ import annotations

import datetime
import ipaddress
import logging
import os
import socket
import stat
from pathlib import Path
from typing import Iterable, Optional, Tuple

logger = logging.getLogger(__name__)


def default_tls_dir() -> Path:
    """Resolve writable directory for local TLS key/certificate material."""
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        return Path(override) / "tls"
    try:
        from assistant.config import get_setting
        cfg_dir = str(get_setting("vave_data_dir", "") or "")
        if cfg_dir:
            return Path(cfg_dir) / "tls"
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
    from assistant import paths
    return paths.data_root() / "tls"


def _discover_local_ips() -> list[str]:
    found = {"127.0.0.1"}
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip:
                found.add(ip)
    except OSError:
        pass
    return sorted(found)


def _existing_cert_valid(cert_path: Path, key_path: Path, min_remaining_days: int = 7) -> bool:
    if not cert_path.exists() or not key_path.exists():
        return False
    try:
        from cryptography import x509

        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        expiry = getattr(cert, "not_valid_after_utc", None)
        if expiry is None:
            expiry = cert.not_valid_after.replace(tzinfo=datetime.timezone.utc)
        cutoff = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(
            days=min_remaining_days)
        return expiry > cutoff
    except Exception:
        return False


def ensure_local_tls_cert(
    cert_dir: Optional[Path] = None,
    host_ips: Optional[Iterable[str]] = None,
    valid_days: int = 365,
) -> Tuple[Path, Path]:
    """Return paths `(cert_path, key_path)`, generating a self-signed cert if needed."""
    target_dir = Path(cert_dir) if cert_dir is not None else default_tls_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    cert_path = target_dir / "vave-local.crt"
    key_path = target_dir / "vave-local.key"

    if _existing_cert_valid(cert_path, key_path):
        return cert_path, key_path

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "VAVE Local Control Plane"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "VAVE"),
    ])

    sans: list[x509.GeneralName] = [x509.DNSName("localhost")]
    try:
        local_name = socket.gethostname()
        if local_name and local_name != "localhost":
            sans.append(x509.DNSName(local_name))
    except OSError:
        pass

    ip_candidates = list(host_ips) if host_ips is not None else _discover_local_ips()
    seen_ips = set()
    for raw_ip in ip_candidates:
        try:
            addr = ipaddress.ip_address(str(raw_ip).strip())
        except ValueError:
            continue
        if addr not in seen_ips:
            seen_ips.add(addr)
            sans.append(x509.IPAddress(addr))

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now_utc - datetime.timedelta(minutes=5))
        .not_valid_after(now_utc + datetime.timedelta(days=max(1, int(valid_days))))
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )

    key_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)

    key_path.write_bytes(key_pem)
    try:
        key_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        logger.debug("Could not restrict permissions on %s", key_path)
    cert_path.write_bytes(cert_pem)
    return cert_path, key_path
