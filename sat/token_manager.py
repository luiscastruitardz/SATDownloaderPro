"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/token_manager.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(slots=True)
class SatToken:
    """Token de autenticación del SAT."""

    value: str
    created_at: datetime
    expires_at: datetime

    @property
    def is_expired(self) -> bool:
        return datetime.now(timezone.utc) >= self.expires_at


class TokenManager:
    """Administra el token obtenido del SAT."""

    def __init__(self) -> None:
        self._token: SatToken | None = None

    def set_token(
        self,
        value: str,
        lifetime_minutes: int = 5,
    ) -> SatToken:
        now = datetime.now(timezone.utc)

        self._token = SatToken(
            value=value,
            created_at=now,
            expires_at=now + timedelta(
                minutes=lifetime_minutes
            ),
        )

        return self._token

    def get_token(self) -> SatToken | None:
        return self._token

    def clear(self) -> None:
        self._token = None

    def is_valid(self) -> bool:
        return (
            self._token is not None
            and not self._token.is_expired
        )