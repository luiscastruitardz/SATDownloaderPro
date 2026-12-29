"""Lo que consultan los equipos de pólizas."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import consultation, xml_service
from core.profile import Profile
from core.workspace import Workspace
from reports.missing_xml import metadata_folder, saved_metadata

RFC = "AAA010101AAA"
HEADER = "Uuid~RfcEmisor~NombreEmisor~RfcReceptor~NombreReceptor~RfcPac~FechaEmision~FechaCertificacionSat~Monto~EfectoComprobante~Estatus~FechaCancelacion"


def line(uuid: str, kind: str, status: str = "1") -> str:
    return f"{uuid}~{RFC}~EMPRESA~PEPJ800101AAA~JUAN PEREZ~SAT970701NN3~2026-11-05 10:00:00~2026-11-05 10:00:01~9876.54~{kind}~{status}~"


class ConsultationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.documents = self.root / "Documentos"
        patch = mock.patch.object(consultation, "documents", return_value=self.documents)
        patch.start()
        self.addCleanup(patch.stop)
        self.admin = self.workspace("admin", Profile())
        self.reader = self.workspace("polizas", Profile("polizas", str(self.root / "cfdi")))
        self.shared = self.root / "cfdi" / "Consulta"
        self.book = self.write(self.documents / "EMPRESAS" / "EMPRESA" / "BANCOS" / "BANCOS 2026 EMPRESA.xlsx", "libro")
        self.write(self.book.with_name("BANCOS 2026 EMPRESA_backup_20261222.xlsx"), "respaldo")

    def workspace(self, name: str, profile: Profile) -> Workspace:
        root = self.root / name
        workspace = Workspace(
            database_file=root / "db.db", config_file=root / "config.json", credentials_file=root / "efirmas.json",
            lock_file=root / "lock", log_file=root / "x.log", packages_dir=root / "paquetes",
            default_cfdi_dir=self.root / "cfdi", profile=profile,
        )
        workspace.credentials().add_company(RFC, "EMPRESA SA DE CV")
        return workspace

    @staticmethod
    def write(path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def own(self, section: str) -> Path:
        return self.documents / "SATDownloaderPro" / section / RFC

    def files(self) -> set[str]:
        return {path.relative_to(self.shared).as_posix() for path in self.shared.rglob("*") if path.is_file()}

    def test_nothing_is_copied_until_activated(self):
        self.assertEqual(consultation.publish(self.admin), [])
        self.assertFalse(self.shared.exists())

    def test_copies_only_what_is_needed(self):
        self.shared.mkdir(parents=True)
        self.write(self.own("DIOT") / "2026-11" / "decisiones.json", "{}")
        self.write(self.own("DIOT") / "2026-11" / "DIOT.xlsx", "excel")
        returned = self.write(self.own("Impuestos") / "2026-11" / "declaraciones.json", "{}")
        self.write(self.own("Validación") / "aceptadas.json", "{}")
        self.write(self.own("Reportes") / "Nominas.json", "sueldos")
        self.assertEqual(consultation.publish(self.admin), [])
        expected = {"EMPRESAS/EMPRESA/BANCOS/BANCOS 2026 EMPRESA.xlsx", f"DIOT/{RFC}/2026-11/decisiones.json",
                    f"Impuestos/{RFC}/2026-11/declaraciones.json", f"Validación/{RFC}/aceptadas.json"}
        self.assertEqual(self.files(), expected)
        copy = self.shared / "EMPRESAS" / "EMPRESA" / "BANCOS" / self.book.name
        self.assertEqual(copy.stat().st_mtime_ns, self.book.stat().st_mtime_ns)  # dice de cuándo es la información

        # Lo que no cambió no se copia otra vez; lo que cambió o se quitó, sí se refleja.
        with mock.patch.object(consultation.shutil, "copyfile", side_effect=AssertionError):
            self.assertEqual(consultation.publish(self.admin), [])
        self.book.write_text("libro nuevo", encoding="utf-8")
        os.utime(self.book, (2_000_000_000, 2_000_000_000))
        returned.unlink()
        consultation.publish(self.admin)
        self.assertEqual(copy.read_text(encoding="utf-8"), "libro nuevo")
        self.assertEqual(self.files(), expected - {f"Impuestos/{RFC}/2026-11/declaraciones.json"})

    def test_busy_file_is_reported_and_keeps_the_previous_copy(self):
        self.shared.mkdir(parents=True)
        consultation.publish(self.admin)
        os.utime(self.book, (2_000_000_000, 2_000_000_000))
        with mock.patch.object(consultation.shutil, "copyfile", side_effect=PermissionError(13, "en uso")):
            problems = consultation.publish(self.admin)
        self.assertEqual(len(problems), 1)
        self.assertIn(self.book.name, problems[0])
        self.assertEqual(self.files(), {"EMPRESAS/EMPRESA/BANCOS/BANCOS 2026 EMPRESA.xlsx"})  # sin temporales

    def test_metadata_has_no_wages(self):
        self.shared.mkdir(parents=True)
        base = self.root / "cfdi"
        rows = [line("U-NOMINA", "N", "0"), line("U-VENTA", "I"), line("U-RARO", "Nómina")]
        own = self.write(base / "EmitidosMetadata" / RFC / "2026-11" / "m.txt", "\n".join([HEADER, *rows]))
        self.write(base / "EmitidosMetadata" / RFC / "otra.txt", "Uuid~Monto\nX~5")
        problems = consultation.publish(self.admin)
        self.assertEqual(len(problems), 1)  # sin saber cuáles son nómina no se copia
        text = (self.shared / "EmitidosMetadata" / RFC / "2026-11" / "m.txt").read_text(encoding="utf-8")
        self.assertEqual((text.count("9876.54"), text.count("PEREZ"), text.count("PEPJ")), (1, 1, 1))  # solo la venta
        _, before = saved_metadata(own.parent)
        _, after = saved_metadata(self.shared / "EmitidosMetadata" / RFC)
        for uuid, row in before.items():
            for name in ("Estatus", "FechaEmision", "EfectoComprobante", "FechaCancelacion"):
                self.assertEqual(after[uuid][name], row[name])
        self.assertEqual(metadata_folder(base, "Emitidos", RFC), base / "EmitidosMetadata" / RFC)
        own.unlink()
        own.parent.rmdir()
        (base / "EmitidosMetadata" / RFC / "otra.txt").unlink()
        (base / "EmitidosMetadata" / RFC).rmdir()
        self.assertEqual(metadata_folder(base, "Emitidos", RFC), self.shared / "EmitidosMetadata" / RFC)

    def test_restricted_reads_the_shared_copy_and_never_publishes(self):
        self.shared.mkdir(parents=True)
        self.write(self.own("Validación") / "aceptadas.json", json.dumps({"facturas": {"U1": {}}}))
        consultation.publish(self.admin)
        self.assertEqual(consultation.books(self.reader), self.shared / "EMPRESAS")
        self.assertEqual(consultation.books(self.admin), self.documents / "EMPRESAS")
        self.assertEqual(consultation.saved(self.reader, self.own("DIOT")), self.shared / "DIOT" / RFC)
        self.assertEqual(consultation.saved(self.admin, self.own("DIOT")), self.own("DIOT"))
        accepted = xml_service.accepted(self.reader, RFC)
        self.assertEqual((accepted.path, list(accepted.invoices)), (self.shared / "Validación" / RFC / "aceptadas.json", ["U1"]))
        self.assertFalse(consultation.active(self.reader))


if __name__ == "__main__":
    unittest.main()
