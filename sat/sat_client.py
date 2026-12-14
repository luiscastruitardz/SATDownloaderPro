"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/sat_client.py
Versión    : 3.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from datetime import datetime

from sat import endpoints
from sat.authentication_service import AuthenticationService
from sat.download_service import SatDownloadService
from sat.fiel import Fiel, FielError
from sat.request_manager import DownloadParameters, FolioParameters
from sat.request_persistence import RequestPersistenceService
from sat.request_service import SatRequestService
from sat.request_state import RequestStateService
from sat.token_manager import TokenManager
from sat.verify_service import SatVerifyService
from sat.package_state import PackageStateService

from database.repositories.package_facade import PackageFacade
from shared.constants import Constants
from models.entities import DownloadPackage
from models.enums import DownloadStatus


class SatClient:
    """Punto de entrada principal para las operaciones con el SAT."""

    def __init__(self) -> None:
        self.authentication = AuthenticationService()
        self.tokens = TokenManager()
        self.fiel: Fiel | None = None

        self.requests = SatRequestService()
        self.persistence = RequestPersistenceService()
        self.state = RequestStateService()

        self.package_state = PackageStateService()
        self.verify = SatVerifyService()
        self.downloads = SatDownloadService()

        self.packages = PackageFacade()

    def configure(self, fiel: Fiel) -> None:
        """Asigna la e.firma a todos los servicios que firman peticiones."""

        if not fiel.is_current():
            raise FielError(
                "La e.firma no está vigente "
                f"(vence {fiel.valid_until:%d/%m/%Y})."
            )

        self.fiel = fiel
        self.tokens.clear()

        for service in (
            self.authentication,
            self.requests,
            self.verify,
            self.downloads,
        ):
            configure = getattr(service, "configure", None)
            if configure is not None:
                configure(fiel)

    def authenticate(self, fiel: Fiel | None = None):
        """
        Obtiene un token nuevo del SAT.

        El token dura 5 minutos; se guarda con un margen para renovarlo
        antes de que venza.
        """

        if fiel is not None:
            self.configure(fiel)

        if self.fiel is None:
            raise RuntimeError("Primero cargue la e.firma.")

        result = self.authentication.authenticate()

        if result.success and result.token:
            self.set_authentication_token(
                result.token,
                Constants.TOKEN_REFRESH_MINUTES,
            )

        return result

    def ensure_authenticated(self) -> None:
        """Renueva el token si ya venció y hay e.firma cargada."""

        if self.is_authenticated():
            return

        if self.fiel is None:
            raise RuntimeError("No existe un token SAT válido.")

        result = self.authenticate()

        if not result.success:
            raise RuntimeError(
                f"El SAT rechazó la autenticación: {result.message}"
            )

    def is_authenticated(self) -> bool:
        """Indica si existe un token SAT vigente."""

        return self.tokens.is_valid()

    def authentication_endpoint(self) -> str:
        """Devuelve el endpoint de autenticación."""

        return endpoints.AUTH_URL

    def set_authentication_token(
        self,
        token: str,
        lifetime_minutes: int = 5,
    ) -> None:
        """Guarda el token obtenido del SAT."""

        self.tokens.set_token(
            token,
            lifetime_minutes,
        )

    def process_authentication_response(
        self,
        xml_response: str,
    ):
        """Procesa y almacena el token de una respuesta SAT."""

        result = self.authentication.parse_response(
            xml_response
        )

        if result.success and result.token:
            self.set_authentication_token(
                result.token
            )

        return result

    def request_download(
        self,
        parameters: DownloadParameters | FolioParameters,
    ):
        """Envía una solicitud de descarga al SAT."""

        self.ensure_authenticated()

        token = self.tokens.get_token().value

        response = self.requests.send_request(
            parameters=parameters,
            token=token,
        )

        result = self.requests.parse_response(
            response
        )

        if result.success:
            self.persistence.persist(result)

        return result

    def verify_request(
        self,
        request_id: str,
    ):
        """Consulta el estado de una solicitud SAT."""

        self.ensure_authenticated()

        token = self.tokens.get_token().value

        response = self.verify.send_request(
            request_id=request_id,
            token=token,
        )

        result = self.verify.parse_response(
            response
        )

        if result.is_failed:
            self.state.transition(
                request_id,
                DownloadStatus.ERROR,
            )

        if result.is_finished:
            self.state.transition(
                request_id,
                DownloadStatus.READY,
            )

            for package_id in result.packages:
                existing = self.packages.get(
                    package_id
                )

                if existing is None:
                    self.packages.create(
                        DownloadPackage(
                            package_id=package_id,
                            request_id=request_id,
                            status=DownloadStatus.READY,
                            created_at=datetime.now(),
                        )
                    )

        return result

    def download_package(
        self,
        package_id: str,
        request_id: str | None = None,
    ):
        """Descarga y persiste un paquete SAT."""

        self.ensure_authenticated()

        package = self.packages.get(
            package_id
        )

        if package is None:
            if request_id is None:
                raise RuntimeError(
                    "El paquete SAT no existe."
                )

            self.packages.create(
                DownloadPackage(
                    package_id=package_id,
                    request_id=request_id,
                    status=DownloadStatus.READY,
                    created_at=datetime.now(),
                )
            )

            package = self.packages.get(
                package_id
            )

        if request_id is None:
            request_id = package.request_id

        self.state.transition(
            request_id,
            DownloadStatus.DOWNLOADING,
        )

        self.package_state.transition(
            package_id,
            DownloadStatus.DOWNLOADING,
        )

        token = self.tokens.get_token().value

        try:
            response = self.downloads.send_request(
                package_id=package_id,
                token=token,
            )

            parsed = self.downloads.parse_response(
                response,
                package_id,
            )

            result = self.downloads.download_response(
                parsed
            )

            if result.downloaded:
                self.package_state.transition(
                    package_id,
                    DownloadStatus.COMPLETED,
                )

            else:
                self.package_state.transition(
                    package_id,
                    DownloadStatus.ERROR,
                )

                self.state.transition(
                    request_id,
                    DownloadStatus.ERROR,
                )

            return result

        except Exception:
            self.packages.update_status(
                package_id,
                DownloadStatus.ERROR,
            )

            self.state.transition(
                request_id,
                DownloadStatus.ERROR,
            )

            raise