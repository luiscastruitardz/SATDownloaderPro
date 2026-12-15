"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/key_manager.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from pathlib import Path

from sat.authentication import AuthenticationManager, SigningKey


class KeyManager:
    """Administrador de la llave privada de e.firma."""

    def __init__(self) -> None:
        self._authentication = AuthenticationManager()

    def load(
        self,
        key_path: str | Path,
        password: str,
    ) -> SigningKey:
        """Carga y valida una llave privada .key."""
        return self._authentication.load_private_key(
            key_path,
            password,
        )