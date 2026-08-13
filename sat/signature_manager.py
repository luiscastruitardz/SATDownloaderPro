"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/signature_manager.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from sat.authentication import SigningKey


class SignatureManager:
    """Genera firmas digitales para las comunicaciones con el SAT."""

    def sign(
        self,
        signing_key: SigningKey,
        data: bytes,
    ) -> bytes:
        """Firma datos utilizando SHA-256."""

        return signing_key.key.sign(
            data,
            padding.PKCS1v15(),
            hashes.SHA256(),
        )