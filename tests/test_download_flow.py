"""
Pruebas del flujo automático: registro, verificación con reintentos,
solicitudes atoradas, límite de 2 solicitudes y orden de carpetas.

Todo usa una carpeta temporal y su propia base de datos.
"""

from __future__ import annotations

import io
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

from database.download_store import DownloadStore
from models.enums import (
    DownloadDirection,
    PackageState,
    RequestType,
    SatRequestState,
)
from sat.download_flow import (
    DownloadFlow,
    LastAttemptWarning,
    RequestLimitError,
    SatRejectedError,
)
from sat.download_response import DownloadResponse
from sat.request_manager import DownloadParameters
from sat.request_response import RequestResponse
from sat.soap_client import SatServiceError
from sat.verify_response import VerifyResponse
from sat.xml_organizer import XmlOrganizer, read_cfdi_info

RFC = "CLA240930JS9"
UUID_A = "670F25ED-3DF5-4C36-97ED-287CCFAFC7E4"
UUID_B = "2816FB32-93AC-47F6-A1E6-C5BE7B966DCD"


def cfdi(uuid: str, fecha: str, version: str = "4") -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/{version}"
    xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital"
    Version="{version}.0" Fecha="{fecha}" Total="116.00">
  <cfdi:Emisor Rfc="EKU9003173C9" Nombre="PROVEEDOR"/>
  <cfdi:Receptor Rfc="{RFC}" Nombre="CIGSA LAGUNA"/>
  <cfdi:Complemento>
    <tfd:TimbreFiscalDigital Version="1.1" UUID="{uuid.lower()}"/>
  </cfdi:Complemento>
</cfdi:Comprobante>""".encode("utf-8")


def zip_of(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


class FakeGateway:
    """SAT simulado: cada llamada toma la siguiente respuesta preparada."""

    rfc = RFC

    def __init__(self) -> None:
        self.request_responses: list = []
        self.verify_responses: list = []
        self.download_responses: dict[str, list] = {}
        self.calls: list[tuple[str, str]] = []

    @staticmethod
    def _next(queue):
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def request(self, parameters):
        self.calls.append(("request", parameters.rfc))
        return self._next(self.request_responses)

    def verify(self, request_id):
        self.calls.append(("verify", request_id))
        return self._next(self.verify_responses)

    def download(self, package_id):
        self.calls.append(("download", package_id))
        return self._next(self.download_responses[package_id])


def accepted(request_id="3c0438fb-2742-4f80-ac2e-8a8ae1d27127"):
    return RequestResponse(
        success=True, status_code="5000", message="Solicitud Aceptada",
        request_id=request_id,
    )


def in_progress():
    return VerifyResponse(
        success=True, status_code="5000", request_status="2",
        request_status_code="5000",
    )


def finished(*packages, count=2):
    return VerifyResponse(
        success=True, status_code="5000", request_status="3",
        request_status_code="5000", number_of_cfdis=count, packages=packages,
    )


class Clock:
    def __init__(self, start: datetime) -> None:
        self.value = start

    def __call__(self) -> datetime:
        return self.value

    def advance(self, **delta) -> None:
        self.value += timedelta(**delta)


class DownloadFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.store = DownloadStore(self.root / "prueba.db")
        self.gateway = FakeGateway()
        self.clock = Clock(datetime(2026, 12, 15, 9, 0, 0))
        self.flow = DownloadFlow(
            gateway=self.gateway,
            store=self.store,
            organizer=XmlOrganizer(self.root / "DescargaMasiva"),
            packages_dir=self.root / "paquetes",
            now=self.clock,
        )

    def tearDown(self) -> None:
        self.store.close()
        self._temp.cleanup()

    def params(self, **overrides) -> DownloadParameters:
        values = dict(
            rfc=RFC,
            start=datetime(2026, 12, 7),
            end=datetime(2026, 12, 12, 23, 59, 59),
            direction=DownloadDirection.RECEIVED,
            request_type=RequestType.XML,
        )
        values.update(overrides)
        return DownloadParameters(**values)

    # -- solicitar ---------------------------------------------------------

    def test_request_is_registered_and_first_check_scheduled(self):
        self.gateway.request_responses.append(accepted())

        stored = self.flow.request(self.params())

        again = self.store.get_request(stored.request_id)
        self.assertEqual(again.state, SatRequestState.PENDING)
        self.assertEqual(again.rfc, RFC)
        self.assertEqual(again.next_check_at, self.clock.value + timedelta(minutes=2))
        self.assertIn("Vigente", again.filters)

    def test_cancelled_request_is_no_longer_checked(self):
        self.gateway.request_responses.append(accepted())
        stored = self.flow.request(self.params())

        self.assertTrue(self.store.cancel_request(stored.request_id, self.clock.value))
        self.assertFalse(self.store.cancel_request(stored.request_id, self.clock.value))

        again = self.store.get_request(stored.request_id)
        self.assertEqual(again.state, SatRequestState.CANCELLED)
        self.assertEqual(again.state.label, "Cancelada")
        self.clock.advance(hours=1)
        self.assertEqual(self.flow.due_requests(), [])

    def test_second_identical_request_needs_confirmation_and_third_is_blocked(self):
        self.gateway.request_responses += [accepted("a" * 8), accepted("b" * 8)]
        self.flow.request(self.params())

        self.assertEqual(self.flow.uses_left(self.params()), 1)

        with self.assertRaises(LastAttemptWarning):
            self.flow.request(self.params())

        self.flow.request(self.params(), confirm_last_attempt=True)

        with self.assertRaises(RequestLimitError):
            self.flow.request(self.params(), confirm_last_attempt=True)

        # Cambiar el periodo un día ya es otra solicitud.
        self.assertEqual(
            self.flow.uses_left(self.params(end=datetime(2026, 12, 13, 23, 59, 59))),
            2,
        )

    def test_a_period_used_up_in_the_sat_is_remembered(self):
        self.gateway.request_responses.append(
            RequestResponse(success=False, status_code="5002", message="Se han agotado")
        )
        with self.assertRaises(SatRejectedError):
            self.flow.request(self.params())

        self.assertEqual(self.flow.uses_left(self.params()), 0)
        with self.assertRaises(RequestLimitError):
            self.flow.request(self.params(), confirm_last_attempt=True)
        self.assertEqual(len(self.gateway.calls), 1)  # al SAT solo se le preguntó una vez

        self.assertEqual(self.flow.uses_left(self.params(end=datetime(2026, 12, 13, 23, 59, 59))), 2)

    def test_rejected_request_is_not_registered(self):
        self.gateway.request_responses.append(
            RequestResponse(success=False, status_code="5005", message="Duplicada")
        )

        with self.assertRaises(SatRejectedError):
            self.flow.request(self.params())

        self.assertEqual(self.store.list_requests(), [])

    def test_request_for_another_rfc_is_refused(self):
        with self.assertRaises(ValueError):
            self.flow.request(self.params(rfc="EKU9003173C9"))

    # -- verificar ---------------------------------------------------------

    def _requested(self):
        self.gateway.request_responses.append(accepted())
        return self.flow.request(self.params())

    def test_nothing_is_checked_before_its_time(self):
        self._requested()
        self.assertEqual(self.flow.process_due(), [])
        self.assertEqual([c for c in self.gateway.calls if c[0] == "verify"], [])

    def test_requests_of_another_company_are_left_to_its_own_efirma(self):
        stored = self._requested()
        other = replace(stored, request_id="otra-empresa-1", rfc="CIG170717P5A", fingerprint="otra")
        self.store.add_request(other)
        self.clock.value += timedelta(minutes=3)

        due = [item.request_id for item in self.flow.due_requests()]

        self.assertEqual(due, [stored.request_id])
        self.assertNotIn(other.request_id, due)

    def test_transient_404_keeps_request_alive_and_backs_off(self):
        stored = self._requested()
        self.gateway.verify_responses += [
            VerifyResponse(success=False, status_code="404", message="Error no controlado."),
            SatServiceError("No se pudo conectar con el SAT"),
        ]

        self.clock.advance(minutes=2)
        self.flow.process_due()
        after_first = self.store.get_request(stored.request_id)
        self.assertEqual(after_first.state, SatRequestState.PENDING)
        self.assertEqual(after_first.error_count, 1)
        self.assertIn("404", after_first.sat_message)
        self.assertEqual(after_first.next_check_at, self.clock.value + timedelta(minutes=5))

        self.clock.advance(minutes=5)
        self.flow.process_due()
        after_second = self.store.get_request(stored.request_id)
        self.assertEqual(after_second.state, SatRequestState.PENDING)
        self.assertEqual(after_second.error_count, 2)
        self.assertEqual(after_second.next_check_at, self.clock.value + timedelta(minutes=10))

    def test_request_is_marked_stalled_after_two_hours(self):
        stored = self._requested()
        self.gateway.verify_responses.append(in_progress())

        self.clock.advance(hours=2, minutes=1)
        self.flow.process_due()

        again = self.store.get_request(stored.request_id)
        self.assertEqual(again.state, SatRequestState.STALLED)
        self.assertIn("otro periodo", again.sat_message)
        # Se sigue verificando por si el SAT la termina.
        self.assertIn(again, self.store.open_requests())

    def test_request_is_given_up_after_limit(self):
        stored = self._requested()
        self.gateway.verify_responses.append(in_progress())

        self.clock.advance(hours=97)
        self.flow.process_due()

        again = self.store.get_request(stored.request_id)
        self.assertEqual(again.state, SatRequestState.FAILED)
        self.assertIsNone(again.next_check_at)

    def test_no_information_is_empty_not_error(self):
        stored = self._requested()
        self.gateway.verify_responses.append(
            VerifyResponse(
                success=True, status_code="5000", request_status="5",
                request_status_code="5004",
            )
        )
        self.clock.advance(minutes=2)
        self.flow.process_due()

        again = self.store.get_request(stored.request_id)
        self.assertEqual(again.state, SatRequestState.EMPTY)
        self.assertEqual(self.store.open_requests(), [])

    def test_fiel_problem_stops_instead_of_retrying(self):
        self._requested()
        self.gateway.verify_responses.append(
            VerifyResponse(success=False, status_code="305", message="Certificado inválido")
        )
        self.clock.advance(minutes=2)

        with self.assertRaises(SatRejectedError):
            self.flow.process_due()

    # -- descargar y ordenar ----------------------------------------------

    def test_finished_request_is_downloaded_and_sorted_by_month(self):
        stored = self._requested()
        package = "3C0438FB-2742-4F80-AC2E-8A8AE1D27127_01"
        self.gateway.verify_responses.append(finished(package))
        self.gateway.download_responses[package] = [
            DownloadResponse(
                success=True, status_code="5000", package_id=package,
                content=zip_of({
                    f"{UUID_A.lower()}.xml": cfdi(UUID_A, "2026-12-07T10:00:00"),
                    f"{UUID_B.lower()}.xml": cfdi(UUID_B, "2026-11-30T18:00:00", "3"),
                }),
            )
        ]

        self.clock.advance(minutes=2)
        reports = self.flow.process_due()

        self.assertEqual(reports[0].state, SatRequestState.DOWNLOADED)
        self.assertEqual(reports[0].new_cfdis, 2)

        base = self.root / "DescargaMasiva" / "Recibidos" / RFC
        self.assertTrue((base / "2026-12" / f"{UUID_A.lower()}.xml").is_file())
        self.assertTrue((base / "2026-11" / f"{UUID_B.lower()}.xml").is_file())
        self.assertTrue((self.root / "paquetes" / RFC / f"{package}.zip").is_file())

        saved_package = self.store.get_package(package)
        self.assertEqual(saved_package.state, PackageState.DOWNLOADED)
        self.assertEqual(saved_package.file_count, 2)
        self.assertEqual(self.store.count_cfdi(RFC), 2)

        again = self.store.get_request(stored.request_id)
        self.assertEqual(again.cfdi_count, 2)
        self.assertIsNotNone(again.finished_at)
        self.assertEqual(self.store.open_requests(), [])

    def test_failed_download_is_retried_then_marked(self):
        stored = self._requested()
        package = "PKG_01"
        self.gateway.verify_responses.append(finished(package))
        failure = DownloadResponse(success=False, status_code="404", message="Error")
        self.gateway.download_responses[package] = [failure] * 5

        self.clock.advance(minutes=2)
        self.flow.process_due()
        self.assertEqual(self.store.get_request(stored.request_id).state, SatRequestState.READY)
        self.assertEqual(self.store.get_package(package).attempts, 1)

        for _ in range(4):
            self.clock.advance(hours=1)
            self.flow.process_due()

        self.assertEqual(self.store.get_package(package).state, PackageState.FAILED)
        self.assertEqual(self.store.get_request(stored.request_id).state, SatRequestState.FAILED)

    def test_same_cfdi_twice_is_not_duplicated(self):
        content = zip_of({"a.xml": cfdi(UUID_A, "2026-12-07T10:00:00")})

        for number, request_id in enumerate(("r1-0000", "r2-0000"), start=1):
            self.gateway.request_responses.append(accepted(request_id))
            self.flow.request(
                self.params(end=datetime(2026, 12, 12 - number, 23, 59, 59)),
            )
            package = f"P{number}_01"
            self.gateway.verify_responses.append(finished(package, count=1))
            self.gateway.download_responses[package] = [
                DownloadResponse(success=True, package_id=package, content=content)
            ]

        self.clock.advance(minutes=2)
        reports = self.flow.process_due()

        self.assertEqual([r.new_cfdis for r in reports], [1, 0])
        self.assertEqual(self.store.count_cfdi(), 1)


class OrganizerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name) / "DescargaMasiva"
        self.organizer = XmlOrganizer(self.base)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_reads_cfdi_33_and_40(self):
        info = read_cfdi_info(cfdi(UUID_A, "2026-12-07T10:00:00", "3"))
        self.assertEqual(info.uuid, UUID_A)
        self.assertEqual(info.receiver_rfc, RFC)
        self.assertEqual(info.issue_date, datetime(2026, 12, 7, 10, 0, 0))

    def test_issued_go_to_emitidos(self):
        package = zip_of({"x.xml": cfdi(UUID_A, "2026-01-15T10:00:00")})
        result = self.organizer.organize(
            package, RFC, DownloadDirection.ISSUED, "P_01"
        )
        expected = self.base / "Emitidos" / RFC / "2026-01" / f"{UUID_A.lower()}.xml"
        self.assertEqual(result.cfdis[0].path, expected)
        self.assertTrue(expected.is_file())

    def test_metadata_goes_to_dm4_metadata_folder(self):
        package = zip_of({"datos.txt": b"Uuid~RfcEmisor\n"})
        result = self.organizer.organize(
            package, RFC, DownloadDirection.RECEIVED, "PKG_01",
            period=(datetime(2026, 12, 7), datetime(2026, 12, 11, 23, 59, 59)),
        )
        expected = self.base / "RecibidosMetadata" / RFC / "2026-12" / "PKG_01.txt"
        self.assertEqual(result.metadata, [expected])
        self.assertEqual(expected.read_bytes(), b"Uuid~RfcEmisor\n")

    def test_metadata_of_several_months_goes_to_the_last_month(self):
        package = zip_of({"datos.txt": b"Uuid~RfcEmisor\n"})
        result = self.organizer.organize(
            package, RFC, DownloadDirection.ISSUED, "ANUAL_01",
            period=(datetime(2026, 1, 1), datetime(2026, 12, 16, 12, 0)),
        )
        expected = self.base / "EmitidosMetadata" / RFC / "2026-12" / "ANUAL_01.txt"
        self.assertEqual(result.metadata, [expected])

    def test_unreadable_xml_is_kept_aside(self):
        package = zip_of({"../../malo.xml": b"<no es cfdi>"})
        result = self.organizer.organize(
            package, RFC, DownloadDirection.RECEIVED, "P_01"
        )
        expected = self.base / "Recibidos" / RFC / "Sin clasificar" / "malo.xml"
        self.assertEqual(result.unsorted, [expected])
        self.assertTrue(expected.is_file())

    def test_existing_file_is_not_overwritten(self):
        # Como lo deja DM4.
        folder = self.base / "Recibidos" / RFC / "2026-12"
        folder.mkdir(parents=True)
        (folder / f"{UUID_A.lower()}.xml").write_bytes(b"original")

        result = self.organizer.organize(
            zip_of({"a.xml": cfdi(UUID_A, "2026-12-07T10:00:00")}),
            RFC, DownloadDirection.RECEIVED, "P_01",
        )

        self.assertFalse(result.cfdis[0].is_new)
        self.assertEqual((folder / f"{UUID_A.lower()}.xml").read_bytes(), b"original")

    def test_entities_are_not_expanded(self):
        evil = b"""<?xml version="1.0"?>
<!DOCTYPE x [<!ENTITY e SYSTEM "file:///c:/windows/win.ini">]>
<Comprobante Fecha="2026-12-07T10:00:00">&e;</Comprobante>"""
        with self.assertRaises(ValueError):
            read_cfdi_info(evil)


if __name__ == "__main__":
    unittest.main()
