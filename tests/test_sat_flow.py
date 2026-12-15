"""
===============================================================================
SAT Downloader Pro
Archivo    : tests/test_sat_flow.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import datetime
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from database.repositories.request_facade import RequestFacade
from models.entities import DownloadRequest
from models.enums import (
    DocumentType,
    DownloadDirection,
    DownloadStatus,
    RequestType,
)
from sat.download_manager import DownloadManager
from sat.download_response import DownloadResponseParser
from sat.request_manager import DownloadParameters
from sat.request_persistence import RequestPersistenceService
from sat.request_response import RequestResponse
from sat.request_response import RequestResponseParser
from sat.sat_client import SatClient
from sat.verify_response import VerifyResponseParser
from shared.paths import Paths


class TestRequestResponseParser(unittest.TestCase):
    """Pruebas del parser de respuesta de solicitud."""

    def test_successful_request(self) -> None:
        xml = (
            "<Response>"
            "<CodEstatus>5000</CodEstatus>"
            "<Mensaje>Solicitud Aceptada</Mensaje>"
            "<IdSolicitud>REQ-0001</IdSolicitud>"
            "</Response>"
        )

        result = RequestResponseParser().parse(xml)

        self.assertTrue(result.success)
        self.assertEqual(
            result.status_code,
            "5000",
        )
        self.assertEqual(
            result.message,
            "Solicitud Aceptada",
        )
        self.assertEqual(
            result.request_id,
            "REQ-0001",
        )

    def test_failed_request(self) -> None:
        xml = (
            "<Response>"
            "<CodEstatus>5001</CodEstatus>"
            "<Mensaje>Solicitud duplicada</Mensaje>"
            "</Response>"
        )

        result = RequestResponseParser().parse(xml)

        self.assertFalse(result.success)
        self.assertEqual(
            result.status_code,
            "5001",
        )
        self.assertEqual(
            result.message,
            "Solicitud duplicada",
        )


class TestVerifyResponseParser(unittest.TestCase):
    """Pruebas del parser de verificación."""

    def test_completed_request(self) -> None:
        xml = (
            "<Response>"
            "<CodEstatus>5000</CodEstatus>"
            "<Mensaje>Solicitud exitosa</Mensaje>"
            "<EstadoSolicitud>3</EstadoSolicitud>"
            "<CodigoEstadoSolicitud>5000</CodigoEstadoSolicitud>"
            "<NumeroCFDIs>25</NumeroCFDIs>"
            "<IdsPaquetes>PKG-001</IdsPaquetes>"
            "<IdsPaquetes>PKG-002</IdsPaquetes>"
            "</Response>"
        )

        result = VerifyResponseParser().parse(xml)

        self.assertTrue(result.success)
        self.assertEqual(
            result.status_code,
            "5000",
        )
        self.assertEqual(
            result.request_status,
            "3",
        )
        self.assertEqual(
            result.request_status_code,
            "5000",
        )
        self.assertEqual(
            result.number_of_cfdis,
            25,
        )
        self.assertEqual(
            result.packages,
            (
                "PKG-001",
                "PKG-002",
            ),
        )


class TestDownloadResponseParser(unittest.TestCase):
    """Pruebas del parser de descarga."""

    def test_successful_download(self) -> None:
        xml = (
            "<Response>"
            "<CodEstatus>5000</CodEstatus>"
            "<Mensaje>Descarga exitosa</Mensaje>"
            "<Paquete>SG9sYSBTQVQ=</Paquete>"
            "</Response>"
        )

        result = DownloadResponseParser().parse(
            xml,
            "PKG-001",
        )

        self.assertTrue(result.success)
        self.assertEqual(
            result.status_code,
            "5000",
        )
        self.assertEqual(
            result.message,
            "Descarga exitosa",
        )
        self.assertEqual(
            result.package_id,
            "PKG-001",
        )
        self.assertEqual(
            result.content,
            b"Hola SAT",
        )

    def test_download_without_content(self) -> None:
        xml = (
            "<Response>"
            "<CodEstatus>5000</CodEstatus>"
            "<Mensaje>Sin contenido</Mensaje>"
            "</Response>"
        )

        result = DownloadResponseParser().parse(
            xml,
            "PKG-EMPTY",
        )

        self.assertFalse(result.success)
        self.assertEqual(
            result.status_code,
            "5000",
        )
        self.assertEqual(
            result.content,
            b"",
        )


class TestDownloadManager(unittest.TestCase):
    """Pruebas de persistencia de paquetes."""

    def test_write_content(self) -> None:
        with TemporaryDirectory() as temp_dir:
            original_downloads = Paths.DOWNLOADS
            original_database_file = Paths.DATABASE_FILE

            try:
                Paths.DOWNLOADS = Path(temp_dir)
                Paths.DATABASE_FILE = (
                    Path(temp_dir) / "test_sat_flow.db"
                )

                manager = DownloadManager()

                result = manager.download(
                    "PKG-001",
                    b"Hola SAT",
                )

                self.assertTrue(
                    result.downloaded
                )
                self.assertTrue(
                    result.file_path.exists()
                )
                self.assertEqual(
                    result.file_path.read_bytes(),
                    b"Hola SAT",
                )

            finally:
                Paths.DOWNLOADS = original_downloads
                Paths.DATABASE_FILE = original_database_file


class TestRequestPersistenceService(unittest.TestCase):
    """Pruebas de persistencia de solicitudes SAT."""

    def test_persist_successful_request(self) -> None:
        class FakeFacade:
            def __init__(self):
                self.requests = []

            def create(self, request):
                self.requests.append(request)

        facade = FakeFacade()

        service = RequestPersistenceService(
            facade
        )

        response = RequestResponse(
            success=True,
            status_code="5000",
            message="Solicitud Aceptada",
            request_id="REQ-PERSIST-TEST-001",
        )

        result = service.persist(
            response
        )

        self.assertEqual(
            result.request_id,
            "REQ-PERSIST-TEST-001",
        )
        self.assertEqual(
            result.request_type.value,
            "XML",
        )
        self.assertEqual(
            result.status.value,
            "PENDING",
        )
        self.assertEqual(
            len(facade.requests),
            1,
        )
        self.assertEqual(
            facade.requests[0].request_id,
            "REQ-PERSIST-TEST-001",
        )

    def test_reject_failed_request(self) -> None:
        service = RequestPersistenceService()

        response = RequestResponse(
            success=False,
            status_code="5001",
            message="Solicitud duplicada",
            request_id="REQ-PERSIST-FAIL",
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "No se puede persistir una solicitud no exitosa.",
        ):
            service.persist(response)

    def test_reject_request_without_id(self) -> None:
        service = RequestPersistenceService()

        response = RequestResponse(
            success=True,
            status_code="5000",
            message="Solicitud Aceptada",
            request_id="",
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "La respuesta SAT no contiene IdSolicitud.",
        ):
            service.persist(response)


class TestSatClientFlow(unittest.TestCase):
    """Pruebas del flujo completo de SatClient."""

    def test_request_verify_and_download(self) -> None:
        package_id = f"PKG-{uuid4().hex[:12]}"

        class FakeRequests:
            def send_request(
                self,
                parameters: DownloadParameters,
                token: str,
            ) -> str:
                self.parameters = parameters
                self.token = token

                return (
                    "<Response>"
                    "<CodEstatus>5000</CodEstatus>"
                    "<Mensaje>Solicitud Aceptada</Mensaje>"
                    "<IdSolicitud>REQ-0001</IdSolicitud>"
                    "</Response>"
                )

            def parse_response(
                self,
                response: str,
            ):
                return RequestResponseParser().parse(
                    response
                )

        class FakeVerify:
            def send_request(
                self,
                request_id: str,
                token: str,
            ) -> str:
                self.request_id = request_id
                self.token = token

                return (
                    "<Response>"
                    "<CodEstatus>5000</CodEstatus>"
                    "<Mensaje>Solicitud exitosa</Mensaje>"
                    "<EstadoSolicitud>3</EstadoSolicitud>"
                    "<CodigoEstadoSolicitud>5000</CodigoEstadoSolicitud>"
                    "<NumeroCFDIs>1</NumeroCFDIs>"
                    f"<IdsPaquetes>{package_id}</IdsPaquetes>"
                    "</Response>"
                )

            def parse_response(
                self,
                response: str,
            ):
                return VerifyResponseParser().parse(
                    response
                )

        class FakeDownloads:
            def send_request(
                self,
                package_id: str,
                token: str,
            ) -> str:
                self.package_id = package_id
                self.token = token

                return (
                    "<Response>"
                    "<CodEstatus>5000</CodEstatus>"
                    "<Mensaje>Descarga exitosa</Mensaje>"
                    "<Paquete>SG9sYSBTQVQ=</Paquete>"
                    "</Response>"
                )

            def parse_response(
                self,
                response: str,
                package_id: str,
            ):
                return DownloadResponseParser().parse(
                    response,
                    package_id,
                )

            def download_response(
                self,
                response,
            ):
                return DownloadManager().download(
                    response.package_id,
                    response.content,
                )

        class FakePersistence:
            def __init__(self):
                self.responses = []
                self.service = RequestPersistenceService()

            def persist(self, response):
                self.responses.append(response)
                return self.service.persist(response)

        with TemporaryDirectory() as temp_dir:
            original_downloads = Paths.DOWNLOADS
            original_database_file = Paths.DATABASE_FILE

            try:
                Paths.DOWNLOADS = Path(
                    temp_dir
                )
                Paths.DATABASE_FILE = (
                    Path(temp_dir) / "test_sat_flow.db"
                )

                client = SatClient()

                client.set_authentication_token(
                    "TOKEN-TEST"
                )

                requests = FakeRequests()
                verify = FakeVerify()
                downloads = FakeDownloads()
                persistence = FakePersistence()

                client.requests = requests
                client.verify = verify
                client.downloads = downloads
                client.persistence = persistence

                class FakeState:
                    def __init__(self):
                        self.transitions = []

                    def transition(self, request_id, status):
                        self.transitions.append(
                            (request_id, status)
                        )

                state = FakeState()

                client.state = state

                parameters = DownloadParameters(
                    rfc="AAA010101AAA",
                    start=datetime.datetime(2026, 1, 1),
                    end=datetime.datetime(2026, 1, 31, 23, 59, 59),
                    direction=DownloadDirection.ISSUED,
                    document_type=DocumentType.INGRESO,
                )

                request = client.request_download(
                    parameters
                )

                self.assertTrue(
                    request.success
                )
                self.assertEqual(
                    request.request_id,
                    "REQ-0001",
                )

                self.assertEqual(
                    len(persistence.responses),
                    1,
                )
                self.assertEqual(
                    persistence.responses[0].request_id,
                    "REQ-0001",
                )

                verification = client.verify_request(
                    "REQ-0001"
                )

                self.assertTrue(
                    verification.success
                )
                self.assertEqual(
                    verification.request_status,
                    "3",
                )
                self.assertEqual(
                    verification.packages,
                    (package_id,),
                )

                download = client.download_package(
                    package_id
                )

                self.assertTrue(
                    download.downloaded
                )
                self.assertEqual(
                    download.package_id,
                    package_id,
                )
                self.assertTrue(
                    download.file_path.exists()
                )
                self.assertEqual(
                    download.file_path.read_bytes(),
                    b"Hola SAT",
                )

                self.assertEqual(
                    requests.token,
                    "TOKEN-TEST",
                )
                self.assertEqual(
                    verify.request_id,
                    "REQ-0001",
                )
                self.assertEqual(
                    verify.token,
                    "TOKEN-TEST",
                )
                self.assertEqual(
                    downloads.package_id,
                    package_id,
                )
                self.assertEqual(
                    downloads.token,
                    "TOKEN-TEST",
                )

            finally:
                Paths.DOWNLOADS = original_downloads
                Paths.DATABASE_FILE = original_database_file


if __name__ == "__main__":
    unittest.main()
