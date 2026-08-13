"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/signature_manager.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from sat.authentication import SigningKey


class SignatureManager:
    """Genera firmas y digest para WS-Security del SAT."""

    def digest(self, data: bytes) -> str:
        """Genera SHA-1 y devuelve Base64."""
        value = hashlib.sha1(data).digest()
        return base64.b64encode(value).decode("ascii")

    def sign(
        self,
        signing_key: SigningKey,
        data: bytes,
    ) -> str:
        """Firma datos con RSA-SHA1 y devuelve Base64."""

        signature = signing_key.key.sign(
            data,
            padding.PKCS1v15(),
            hashes.SHA1(),
        )

        return base64.b64encode(signature).decode("ascii")