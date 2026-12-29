"""Perfil del equipo de pólizas."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.profile import Profile
from core.workspace import Workspace
from sat.credential_store import CredentialError, CredentialStore


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.folder = Path(self._temp.name)

    def workspace(self, profile: Profile) -> Workspace:
        return Workspace(
            database_file=self.folder / "db.db", config_file=self.folder / "config.json",
            credentials_file=self.folder / "efirmas.json", lock_file=self.folder / "lock",
            log_file=self.folder / "x.log", packages_dir=self.folder / "paquetes",
            default_cfdi_dir=self.folder / "cfdi", profile=profile,
        )

    def test_without_file_is_complete(self):
        profile = Profile.load(self.folder / "no-existe.json")
        self.assertFalse(profile.restricted)

    def test_load_restricted(self):
        path = self.folder / "perfil.json"
        path.write_text(json.dumps({
            "perfil": "polizas", "carpeta": r"\\GERENCIACIGSA",
            "empresas": [{"rfc": "cla240930js9", "nombre": "CIGSA LAGUNA"}, {"rfc": ""}],
        }), encoding="utf-8")
        profile = Profile.load(path)
        self.assertTrue(profile.restricted)
        self.assertEqual(profile.folder, r"\\GERENCIACIGSA")
        self.assertEqual(profile.companies, (("CLA240930JS9", "CIGSA LAGUNA"),))

    def test_restricted_uses_network_folder(self):
        workspace = self.workspace(Profile("polizas", r"\\GERENCIACIGSA"))
        workspace.write_config({"carpeta_cfdi": "C:\\otra"})
        self.assertEqual(str(workspace.cfdi_folder / "Recibidos"), "\\\\GERENCIACIGSA\\Recibidos\\")
        self.assertEqual(self.workspace(Profile()).cfdi_folder, Path("C:\\otra"))  # completo: la configurada

    def test_company_without_fiel(self):
        store = CredentialStore(self.folder / "efirmas.json")
        store.add_company("cla240930js9", "CIGSA LAGUNA")
        saved = store.list()[0]
        self.assertEqual((saved.rfc, saved.name, saved.has_fiel), ("CLA240930JS9", "CIGSA LAGUNA", False))
        with self.assertRaises(CredentialError):
            store.load("CLA240930JS9")
        store.add_company("CLA240930JS9", "OTRO NOMBRE")  # no pisa el nombre
        self.assertEqual(store.list()[0].name, "CIGSA LAGUNA")


class CanWriteTests(unittest.TestCase):
    def test_can_write(self):
        from unittest import mock

        from sat import xml_organizer

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "Recibidos" / "AAA010101AAA"
            self.assertIsNone(xml_organizer.write_error(folder))
            self.assertEqual(list(folder.iterdir()), [])  # no deja el archivo de prueba
            with mock.patch.object(xml_organizer.tempfile, "mkstemp", side_effect=PermissionError(5, "Acceso denegado")):
                self.assertIsInstance(xml_organizer.write_error(folder), OSError)


class NetworkFolderTests(unittest.TestCase):
    """Cuenta de red bloqueada: la app abre, explica y hace un solo intento."""

    def test_locked_account(self):
        import os
        from unittest import mock

        from PySide6.QtCore import QThreadPool
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        from ui.context import AppContext
        from ui.main_window import MainWindow

        share = "\\\\EQUIPO-DE-PRUEBA"
        attempts = []
        real_scandir, real_stat = os.scandir, os.stat

        def locked(real):
            def call(path, *args, **kwargs):
                if str(path).startswith(share):
                    attempts.append(str(path))
                    raise OSError(22, "La cuenta está bloqueada", str(path), 1909)
                return real(path, *args, **kwargs)
            return call

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = Workspace(
                database_file=root / "db.db", config_file=root / "config.json",
                credentials_file=root / "efirmas.json", lock_file=root / "lock", log_file=root / "x.log",
                packages_dir=root / "paquetes", default_cfdi_dir=root / "cfdi",
                profile=Profile("polizas", share, (("AAA010101AAA", "EMPRESA"),)),
            )
            with mock.patch("os.scandir", locked(real_scandir)), mock.patch("os.stat", locked(real_stat)):
                ctx = AppContext(workspace, auto_process=False)
                try:
                    window = MainWindow(ctx)
                    QThreadPool.globalInstance().waitForDone(5000)
                    app.processEvents()
                    for index in range(len(window.pages)):
                        window.go(index)
                    window.go(0)
                    self.assertEqual(len(attempts), 1, attempts)
                    self.assertIn("bloqueada", window.pages[0].folder_text.text())
                    self.assertTrue(window.pages[0].coverage_card.isHidden())
                    names = [name for _, name, _ in window.sections]
                    page = {name: window.pages[index] for index, name in enumerate(names)}
                    self.assertFalse(page["Reportes"].payments.run.isEnabled())

                    # Ningún módulo insiste: cada intento puede bloquear la cuenta.
                    ctx.set_company("BBB010101BBB")
                    window.go(names.index("XML Descargados"))
                    page["XML Descargados"].reload.click()
                    page["DIOT"]._load()
                    page["IVA"].preview._calculate()
                    page["IVA"].check._validate()
                    page["Impuestos"]._calculate()
                    QThreadPool.globalInstance().waitForDone(5000)
                    app.processEvents()
                    self.assertEqual(len(attempts), 1, attempts)
                    for status in (page["XML Descargados"].status, page["DIOT"].status, page["IVA"].preview.status,
                                   page["IVA"].check.status, page["Impuestos"].status):
                        self.assertIn("bloqueada", status.text())

                    # Solo consultan: nada de marcar, aplicar, cargar ni autorizar.
                    diot, xml, vat = page["DIOT"], page["XML Descargados"], page["IVA"]
                    for widget in (diot.yes, diot.no, diot.note, diot.apply, diot.generate, xml.accept_rows, xml.undo,
                                   vat.check.pick_return, page["Impuestos"].pick_return, page["Impuestos"].clear_return):
                        self.assertTrue(widget.isHidden())
                    self.assertFalse(any(widget.isHidden() for widget in (diot.load, diot.export, diot.compare, xml.export, vat.check.run)))

                    # Sin sueldos del personal ni reportes de metadata.
                    reports = page["Reportes"]
                    self.assertEqual([card.isHidden() for card in (reports.payroll, reports.missing, reports.metadata)], [True] * 3)
                    self.assertFalse(any(card.isHidden() for card in (
                        reports.payments, reports.withholdings, reports.resico, reports.efos, reports.duplicates)))
                    self.assertEqual(page["XML Descargados"].kind.findData("Nómina"), -1)
                finally:
                    ctx.shutdown()


class NameTests(unittest.TestCase):
    def test_installer_and_app_share_the_name(self):
        import runpy

        from shared.constants import Constants

        installer = runpy.run_path(str(Path(__file__).resolve().parents[1] / "packaging" / "instalador.py"))
        self.assertEqual(installer["TITLE"], Constants.APP_NAME)

    def test_saved_data_stays_where_it_was(self):
        """El nombre visible cambió; las carpetas y la clave de las e.firmas no."""

        from sat import credential_store
        from ui.pages.diot import diot_folder

        self.assertEqual(diot_folder("AAA").parts[-3:], ("SATDownloaderPro", "DIOT", "AAA"))
        self.assertEqual(credential_store._ENTROPY, b"SATDownloaderPro/e.firma/v1")


class SectionsTests(unittest.TestCase):
    def test_restricted_menu(self):
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])
        from ui.main_window import SECTIONS, sections_for

        names = [text for _icon, text, _page in sections_for(Profile("polizas"))]
        self.assertEqual(names, ["Panel", "Descarga masiva", "XML Descargados", "Reportes", "DIOT", "IVA", "Impuestos"])
        self.assertEqual(sections_for(Profile()), SECTIONS)


if __name__ == "__main__":
    unittest.main()
