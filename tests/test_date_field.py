"""Campo de fecha que se escribe y regla de fecha final en Descargar."""

from __future__ import annotations

import os
import unittest

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None


@unittest.skipIf(QApplication is None, "requiere PySide6")
class DateFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        from ui.date_field import DateField

        self.field = DateField()
        self.field.setDate(QDate(2026, 12, 1))
        self.edited, self.rejected = [], []
        self.field.edited.connect(self.edited.append)
        self.field.rejected.connect(self.rejected.append)

    def type(self, text: str) -> None:
        self.field.edit.setText(text)
        self.field.edit.editingFinished.emit()

    def test_typed_date_is_accepted(self):
        self.type("15/12/2026")
        self.assertEqual(self.field.date(), QDate(2026, 12, 15))
        self.assertEqual(self.edited, [QDate(2026, 12, 15)])

    def test_impossible_date_is_rejected_and_restored(self):
        self.type("31/02/2026")
        self.assertEqual(self.field.date(), QDate(2026, 12, 1))
        self.assertEqual(self.field.edit.text(), "01/12/2026")
        self.assertEqual(len(self.rejected), 1)

    def test_date_before_minimum_is_rejected(self):
        self.field.setMinimumDate(QDate(2026, 12, 10))
        self.assertEqual(self.field.date(), QDate(2026, 12, 10))
        self.type("05/12/2026")
        self.assertEqual(self.field.date(), QDate(2026, 12, 10))
        self.assertIn("antes del 10/12/2026", self.rejected[0])

    def test_enter_goes_to_the_next_date_only_if_accepted(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QHBoxLayout, QWidget

        from ui.date_field import DateField

        window, end = QWidget(), DateField()
        layout = QHBoxLayout(window)
        layout.addWidget(self.field)
        layout.addWidget(end)
        self.field.go_next(end)
        self.addCleanup(window.close)
        window.show()
        window.activateWindow()
        QTest.qWaitForWindowActive(window)

        self.field.edit.setFocus()
        self.field.edit.setText("31/02/2026")
        QTest.keyClick(self.field.edit, Qt.Key.Key_Return)
        self.assertIs(window.focusWidget(), self.field.edit)

        self.field.edit.setText("15/12/2026")
        QTest.keyClick(self.field.edit, Qt.Key.Key_Return)
        self.assertIs(window.focusWidget(), end.edit)
        self.assertEqual(self.field.date(), QDate(2026, 12, 15))
        self.assertEqual(self.edited, [QDate(2026, 12, 15)])

    def test_date_after_maximum_is_rejected(self):
        self.field.setMaximumDate(QDate(2026, 12, 15))
        self.type("16/12/2026")
        self.assertEqual(self.field.date(), QDate(2026, 12, 1))
        self.assertTrue(self.rejected)


@unittest.skipIf(QApplication is None, "requiere PySide6")
class PeriodRuleTests(unittest.TestCase):
    """En Reportes y Descargar: la final copia la inicial y nunca queda antes."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_end_follows_start_and_cannot_be_before(self):
        from ui.pages.reports import PeriodPicker

        picker = PeriodPicker()
        picker.start.edit.setText("10/11/2026")
        picker.start.edit.editingFinished.emit()

        self.assertEqual(picker.end.date(), QDate(2026, 11, 10))
        self.assertEqual(picker.group.checkedButton().text(), "Otro")

        picker.end.edit.setText("05/11/2026")
        picker.end.edit.editingFinished.emit()
        self.assertEqual(picker.end.date(), QDate(2026, 11, 10))

        picker.end.edit.setText("20/11/2026")
        picker.end.edit.editingFinished.emit()
        self.assertEqual(picker.period()[1].isoformat(), "2026-11-20")


if __name__ == "__main__":
    unittest.main()
