"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/sat_gateway.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Las tres llamadas al SAT (solicitar, verificar, descargar) con la
    e.firma ya cargada. Renueva el token cuando vence. No guarda nada:
    el registro lo lleva sat/download_flow.py.
===============================================================================
"""

from __future__ import annotations

from sat.authentication_service import AuthenticationService
from sat.download_response import DownloadResponse
from sat.download_service import SatDownloadService
from sat.fiel import Fiel, FielError
from sat.request_manager import DownloadParameters, FolioParameters
from sat.request_response import RequestResponse
from sat.request_service import SatRequestService
from sat.token_manager import TokenManager
from sat.verify_response import VerifyResponse
from sat.verify_service import SatVerifyService
from shared.constants import Constants


class SatAuthenticationError(RuntimeError):
    """El SAT no aceptó la e.firma."""


class SatGateway:
    """Llamadas firmadas al servicio de descarga masiva."""

    def __init__(self, fiel: Fiel) -> None:
        if not fiel.is_current():
            raise FielError(
                f"La e.firma no está vigente (vence {fiel.valid_until:%d/%m/%Y})."
            )

        self.fiel = fiel
        self._tokens = TokenManager()

        self._authentication = AuthenticationService()
        self._requests = SatRequestService()
        self._verify = SatVerifyService()
        self._downloads = SatDownloadService()

        for service in (
            self._authentication,
            self._requests,
            self._verify,
            self._downloads,
        ):
            service.configure(fiel)

    @property
    def rfc(self) -> str:
        return self.fiel.rfc

    def _token(self) -> str:
        if not self._tokens.is_valid():
            result = self._authentication.authenticate()

            if not result.success or not result.token:
                raise SatAuthenticationError(
                    f"El SAT rechazó la autenticación: {result.message}"
                )

            self._tokens.set_token(result.token, Constants.TOKEN_REFRESH_MINUTES)

        return self._tokens.get_token().value

    def request(
        self,
        parameters: DownloadParameters | FolioParameters,
    ) -> RequestResponse:
        response = self._requests.send_request(
            parameters=parameters,
            token=self._token(),
        )
        return self._requests.parse_response(response)

    def verify(self, request_id: str) -> VerifyResponse:
        response = self._verify.send_request(
            request_id=request_id,
            token=self._token(),
        )
        return self._verify.parse_response(response)

    def download(self, package_id: str) -> DownloadResponse:
        response = self._downloads.send_request(
            package_id=package_id,
            token=self._token(),
        )
        return self._downloads.parse_response(response, package_id)
