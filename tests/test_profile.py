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
            self.assertTrue(xml_organizer.can_write(folder))
            self.assertEqual(list(folder.iterdir()), [])  # no deja el archivo de prueba
            with mock.patch.object(xml_organizer.tempfile, "mkstemp", side_effect=PermissionError(5, "Acceso denegado")):
                self.assertFalse(xml_organizer.can_write(folder))


class SectionsTests(unittest.TestCase):
    def test_restricted_menu(self):
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])
        from ui.main_window import SECTIONS, sections_for

        names = [text for _icon, text, _page in sections_for(Profile("polizas"))]
        self.assertEqual(names, ["Panel", "Descarga masiva", "Reportes"])
        self.assertEqual(sections_for(Profile()), SECTIONS)


if __name__ == "__main__":
    unittest.main()
