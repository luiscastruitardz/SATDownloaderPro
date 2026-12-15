"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/certificate_manager.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from pathlib import Path

from sat.authentication import AuthenticationManager, CertificateInfo


class CertificateManager:
    """Administrador del certificado de e.firma."""

    def __init__(self) -> None:
        self._authentication = AuthenticationManager()

    def load(
        self,
        certificate_path: str | Path,
    ) -> CertificateInfo:
        """Carga y valida un certificado .cer."""
        return self._authentication.load_certificate(
            certificate_path
        )