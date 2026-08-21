from __future__ import annotations

import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from database.repositories.package_facade import PackageFacade
from database.repositories.request_facade import RequestFacade
from models.entities import DownloadPackage, DownloadRequest
from models.enums import DownloadStatus, RequestType

from sat.download_manager import DownloadManager
from sat.download_response import DownloadResponseParser
from sat.sat_client import SatClient
from sat.verify_response import VerifyResponseParser
from shared.paths import Paths


class FakeState:

    def __init__(self):
        self.transitions = []

    def transition(self, request_id, status):
        self.transitions.append((request_id, status))


class TestSatClientStateFlow(unittest.TestCase):

    def test_verify_moves_request_to_ready(self):
        client = SatClient()
        client.set_authentication_token('TOKEN-TEST')

        state = FakeState()
        client.state = state

        class FakeVerify:

            def send_request(self, request_id, token):
                return (
                    '<Response>'
                    '<CodEstatus>5000</CodEstatus>'
                    '<Mensaje>Solicitud exitosa</Mensaje>'
                    '<EstadoSolicitud>3</EstadoSolicitud>'
                    '<CodigoEstadoSolicitud>5000</CodigoEstadoSolicitud>'
                    '<NumeroCFDIs>1</NumeroCFDIs>'
                    '<IdsPaquetes>PKG-001</IdsPaquetes>'
                    '</Response>'
                )

            def parse_response(self, response):
                return VerifyResponseParser().parse(response)

        client.verify = FakeVerify()

        result = client.verify_request('REQ-STATE-001')

        self.assertTrue(result.success)

        self.assertEqual(
            state.transitions,
            [('REQ-STATE-001', DownloadStatus.READY)],
        )

    def test_download_moves_request_to_downloading_and_completed(self):
        request_id = f"REQ-STATE-{uuid4().hex[:12]}"
        package_id = f"PKG-STATE-{uuid4().hex[:12]}"

        RequestFacade().create(
            DownloadRequest(
                request_id=request_id,
                request_type=RequestType.XML,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        PackageFacade().create(
            DownloadPackage(
                package_id=package_id,
                request_id=request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        client = SatClient()
        client.set_authentication_token("TOKEN-TEST")

        state = FakeState()
        client.state = state

        class FakeDownloads:

            def send_request(self, package_id, token):
                return (
                    "<Response>"
                    "<CodEstatus>5000</CodEstatus>"
                    "<Mensaje>Descarga exitosa</Mensaje>"
                    "<Paquete>SG9sYSBTQVQ=</Paquete>"
                    "</Response>"
                )

            def parse_response(self, response, package_id):
                return DownloadResponseParser().parse(
                    response,
                    package_id,
                )

            def download_response(self, response):
                return DownloadManager().download(
                    response.package_id,
                    response.content,
                )

        client.downloads = FakeDownloads()

        with TemporaryDirectory() as temp_dir:
            original_downloads = Paths.DOWNLOADS

            try:
                Paths.DOWNLOADS = Path(temp_dir)

                result = client.download_package(
                    package_id,
                    request_id,
                )

                self.assertTrue(
                    result.downloaded
                )

                self.assertEqual(
                    state.transitions,
                    [
                        (
                            request_id,
                            DownloadStatus.DOWNLOADING,
                        ),
                        (
                            request_id,
                            DownloadStatus.COMPLETED,
                        ),
                    ],
                )

                package = PackageFacade().get(
                    package_id
                )

                self.assertIsNotNone(
                    package
                )

                self.assertEqual(
                    package.status,
                    DownloadStatus.COMPLETED,
                )

                self.assertIsNotNone(
                    package.downloaded_at
                )

                self.assertIsInstance(
                    package.downloaded_at,
                    datetime,
                )
            finally:
                Paths.DOWNLOADS = original_downloads