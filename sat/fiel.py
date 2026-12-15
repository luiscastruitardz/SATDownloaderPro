"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/fiel.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    e.firma (FIEL) cargada en memoria: certificado .cer, llave privada .key
    y las operaciones que necesita el web service de descarga masiva.

    La contraseña solo se usa para abrir la llave y no se conserva.
===============================================================================
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

# OID 2.5.4.45 (x500UniqueIdentifier): el SAT guarda aquí el RFC del titular.
_RFC_OID = x509.ObjectIdentifier("2.5.4.45")


class FielError(ValueError):
    """Error al cargar o validar la e.firma."""


class Fiel:
    """Certificado y llave privada de e.firma listos para firmar."""

    def __init__(
        self,
        certificate: x509.Certificate,
        private_key: rsa.RSAPrivateKey,
    ) -> None:
        if not isinstance(private_key, rsa.RSAPrivateKey):
            raise FielError("La llave privada no es RSA.")

        if (
            certificate.public_key().public_numbers()
            != private_key.public_key().public_numbers()
        ):
            raise FielError(
                "La llave privada no corresponde al certificado."
            )

        self._certificate = certificate
        self._key = private_key

    # ------------------------------------------------------------------
    # Construcción
    # ------------------------------------------------------------------

    @classmethod
    def from_bytes(
        cls,
        certificate_der: bytes,
        key_der: bytes,
        password: str,
    ) -> "Fiel":
        """Carga la e.firma desde el contenido de los archivos .cer y .key."""

        if not password:
            raise FielError(
                "La contraseña de la llave privada es obligatoria."
            )

        try:
            certificate = x509.load_der_x509_certificate(
                certificate_der
            )
        except ValueError as error:
            raise FielError(
                "El archivo .cer no es un certificado válido."
            ) from error

        try:
            key = serialization.load_der_private_key(
                key_der,
                password=password.encode("utf-8"),
            )
        except (ValueError, TypeError) as error:
            raise FielError(
                "No se pudo abrir la llave privada: "
                "revise el archivo .key y la contraseña."
            ) from error

        return cls(certificate, key)  # type: ignore[arg-type]

    @classmethod
    def from_files(
        cls,
        certificate_path: str | Path,
        key_path: str | Path,
        password: str,
    ) -> "Fiel":
        """Carga la e.firma desde los archivos .cer y .key."""

        certificate_file = Path(certificate_path)
        key_file = Path(key_path)

        if not certificate_file.is_file():
            raise FielError(
                f"No existe el certificado: {certificate_file}"
            )

        if not key_file.is_file():
            raise FielError(
                f"No existe la llave privada: {key_file}"
            )

        return cls.from_bytes(
            certificate_file.read_bytes(),
            key_file.read_bytes(),
            password,
        )

    # ------------------------------------------------------------------
    # Datos del certificado
    # ------------------------------------------------------------------

    @property
    def rfc(self) -> str:
        """RFC del titular (persona moral o física)."""

        values = self._certificate.subject.get_attributes_for_oid(
            _RFC_OID
        )

        if not values:
            raise FielError(
                "El certificado no contiene el RFC del titular."
            )

        # Personas morales: "RFC_EMPRESA / RFC_REPRESENTANTE".
        return str(values[0].value).split("/")[0].strip().upper()

    @property
    def name(self) -> str:
        """Nombre del titular."""

        values = self._certificate.subject.get_attributes_for_oid(
            NameOID.COMMON_NAME
        )

        return str(values[0].value) if values else ""

    @property
    def valid_from(self) -> datetime:
        return self._certificate.not_valid_before_utc

    @property
    def valid_until(self) -> datetime:
        return self._certificate.not_valid_after_utc

    def is_current(self, moment: datetime | None = None) -> bool:
        """Indica si el certificado está vigente."""

        moment = moment or datetime.now(timezone.utc)

        return self.valid_from <= moment <= self.valid_until

    def certificate_base64(self) -> str:
        """Certificado DER en Base64, sin encabezados PEM."""

        return base64.b64encode(
            self._certificate.public_bytes(
                serialization.Encoding.DER
            )
        ).decode("ascii")

    def issuer_name(self) -> str:
        """Nombre del emisor del certificado (RFC 4514)."""

        return self._certificate.issuer.rfc4514_string()

    def serial_number(self) -> str:
        """
        Número de certificado del SAT (20 dígitos).

        El SAT codifica los dígitos como texto ASCII dentro del número de
        serie; si no fuera así se devuelve el número en decimal.
        """

        value = self._certificate.serial_number
        raw = value.to_bytes(
            (value.bit_length() + 7) // 8,
            "big",
        )

        try:
            text = raw.decode("ascii")
        except UnicodeDecodeError:
            return str(value)

        return text if text.isdigit() else str(value)

    # ------------------------------------------------------------------
    # Firma
    # ------------------------------------------------------------------

    def sign_sha1(self, data: bytes) -> str:
        """Firma con RSA-SHA1 (lo que exige el SAT) y devuelve Base64."""

        signature = self._key.sign(
            data,
            padding.PKCS1v15(),
            hashes.SHA1(),
        )

        return base64.b64encode(signature).decode("ascii")

    def verify_sha1(self, signature_base64: str, data: bytes) -> bool:
        """Comprueba una firma hecha con esta e.firma."""

        try:
            self._certificate.public_key().verify(  # type: ignore[union-attr]
                base64.b64decode(signature_base64),
                data,
                padding.PKCS1v15(),
                hashes.SHA1(),
            )
        except Exception:
            return False

        return True
