"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/authentication.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization


@dataclass(slots=True)
class CertificateInfo:
    """Información básica del certificado de e.firma."""

    path: Path
    serial_number: str
    subject: str
    issuer: str


@dataclass(slots=True)
class SigningKey:
    """Llave privada cargada en memoria."""

    path: Path
    key: object


class AuthenticationManager:
    """Administrador de certificados y llave privada del SAT."""

    def load_certificate(
        self,
        certificate_path: str | Path,
    ) -> CertificateInfo:

        path = Path(certificate_path)

        if not path.is_file():
            raise FileNotFoundError(
                f"No existe el certificado: {path}"
            )

        certificate = x509.load_der_x509_certificate(
            path.read_bytes()
        )

        return CertificateInfo(
            path=path,
            serial_number=str(certificate.serial_number),
            subject=certificate.subject.rfc4514_string(),
            issuer=certificate.issuer.rfc4514_string(),
        )

    def load_private_key(
        self,
        key_path: str | Path,
        password: str,
    ) -> SigningKey:

        path = Path(key_path)

        if not path.is_file():
            raise FileNotFoundError(
                f"No existe la llave privada: {path}"
            )

        if not password:
            raise ValueError(
                "La contraseña de la llave privada es obligatoria."
            )

        key = serialization.load_der_private_key(
            path.read_bytes(),
            password=password.encode("utf-8"),
        )

        return SigningKey(
            path=path,
            key=key,
        )