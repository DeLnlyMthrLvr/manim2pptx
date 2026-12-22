"""A private certificate authority for this computer only, and a localhost certificate signed by it.

Office loads add-ins only over https, so the helper needs a certificate the system trusts. The CA's
private key never leaves ~/.manim2pptx/certs, it is limited to signing (path length 0), and the
issued certificate is valid only for localhost / 127.0.0.1 / ::1.
"""

from __future__ import annotations

import datetime as dt
import ipaddress
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .private import private_dir, write_private

CA_NAME = "manim2pptx local CA"


def _write(path: Path, data: bytes, private: bool = False):
    if private:
        write_private(path, data)  # never readable by others, not even for a moment
    else:
        path.write_bytes(data)


def _name(cn: str) -> x509.Name:
    return x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, cn),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "manim2pptx (this computer only)"),
        ]
    )


def paths(folder: Path) -> dict[str, Path]:
    return {
        "ca": folder / "ca.pem",
        "ca_key": folder / "ca-key.pem",
        "cert": folder / "localhost.pem",
        "key": folder / "localhost-key.pem",
    }


def ensure(folder: Path, days: int = 825) -> dict[str, Path]:
    """Create the CA (once) and a fresh localhost certificate. Returns the file paths."""
    private_dir(folder)
    p = paths(folder)
    now = dt.datetime.now(dt.timezone.utc)
    if p["ca"].exists() and p["ca_key"].exists():
        ca_key = serialization.load_pem_private_key(p["ca_key"].read_bytes(), None)
        ca = x509.load_pem_x509_certificate(p["ca"].read_bytes())
    else:
        ca_key = ec.generate_private_key(ec.SECP256R1())
        ca = (
            x509.CertificateBuilder()
            .subject_name(_name(CA_NAME))
            .issuer_name(_name(CA_NAME))
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    key_cert_sign=True,
                    crl_sign=True,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(
                x509.NameConstraints(
                    permitted_subtrees=[
                        x509.DNSName("localhost"),
                        x509.IPAddress(ipaddress.ip_network("127.0.0.0/8")),
                        x509.IPAddress(ipaddress.ip_network("::1/128")),
                    ],
                    excluded_subtrees=None,
                ),
                critical=True,
            )
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256())
        )
        _write(
            p["ca_key"],
            ca_key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            ),
            private=True,
        )
        _write(p["ca"], ca.public_bytes(serialization.Encoding.PEM))

    key = ec.generate_private_key(ec.SECP256R1())
    san = x509.SubjectAlternativeName(
        [
            x509.DNSName("localhost"),
            x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
            x509.IPAddress(ipaddress.ip_address("::1")),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name("localhost"))
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=days))
        .add_extension(san, critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    _write(
        p["key"],
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
        private=True,
    )
    _write(p["cert"], cert.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(serialization.Encoding.PEM))
    return p


def days_left(cert_path: Path) -> int | None:
    if not cert_path.exists():
        return None
    c = x509.load_pem_x509_certificate(cert_path.read_bytes())
    return (c.not_valid_after_utc - dt.datetime.now(dt.timezone.utc)).days
