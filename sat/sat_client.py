"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/sat_client.py
Versión    : 2.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.authentication_service import AuthenticationService
from sat.authentication_transport import AuthenticationTransport
from sat.download_service import SatDownloadService
from sat.request_manager import DownloadParameters
from sat.request_persistence import RequestPersistenceService
from sat.request_service import SatRequestService
from sat.request_state import RequestStateService
from sat.sat_authentication import SatAuthentication
from sat.token_manager import TokenManager
from sat.verify_service import SatVerifyService
from sat.package_state import PackageStateService

from database.repositories.package_facade import PackageFacade
from models.entities import DownloadPackage
from models.enums import DownloadStatus


class SatClient:
    """Punto de entrada principal para las operaciones con el SAT."""

    def __init__(self) -> None:
        self.authentication = AuthenticationService()
        self.authentication_transport = AuthenticationTransport()
        self.sat_authentication = SatAuthentication()
        self.tokens = TokenManager()

        self.requests = SatRequestService()
        self.persistence = RequestPersistenceService()
        self.state = RequestStateService()

        self.package_state = PackageStateService()
        self.verify = SatVerifyService()
        self.downloads = SatDownloadService()

        self.packages = PackageFacade()

    def is_authenticated(self) -> bool:
        """Indica si existe un token SAT vigente."""

        return self.tokens.is_valid()

    def authentication_endpoint(self) -> str:
        """Devuelve el endpoint de autenticación."""

        return self.authentication_transport.endpoint()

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

        result = self.sat_authentication.process_response(
            xml_response
        )

        if result.success and result.token:
            self.set_authentication_token(
                result.token
            )

        return result

    def request_download(
        self,
        parameters: DownloadParameters,
    ):
        """Envía una solicitud de descarga al SAT."""

        if not self.is_authenticated():
            raise RuntimeError(
                "No existe un token SAT válido."
            )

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

        if not self.is_authenticated():
            raise RuntimeError(
                "No existe un token SAT válido."
            )

        token = self.tokens.get_token().value

        response = self.verify.send_request(
            request_id=request_id,
            token=token,
        )

        result = self.verify.parse_response(
            response
        )

        if result.success:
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
                            created_at=__import__(
                                "datetime"
                            ).datetime.now(),
                        )
                    )

        return result

    def download_package(
        self,
        package_id: str,
        request_id: str | None = None,
    ):
        """Descarga y persiste un paquete SAT."""

        if not self.is_authenticated():
            raise RuntimeError(
                "No existe un token SAT válido."
            )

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
                    created_at=__import__(
                        "datetime"
                    ).datetime.now(),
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

                self.state.transition(
                    request_id,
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