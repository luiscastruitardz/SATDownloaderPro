"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/tax_sources.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Datos para la cédula de impuestos que no salen de los XML:

    - Visor de nóminas del SAT (DetalleMensual.RFC..AAAA.xlsx).
    - Auxiliares de Microsip («Mayores y auxiliares»), sueltos o en las hojas
      «IVA Acre», «IVA Tras» y «Ret» del Excel de Bancos. Las cuentas se
      reconocen por su nombre, no por su número, para que sirva en
      cualquier empresa.

    Se leen con calamine: los Excel de Microsip traen atributos que openpyxl
    no acepta.
===============================================================================
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from reports.diot import MONTHS, ZERO

CENT = Decimal("0.01")


def plain(value) -> str:
    """Minúsculas, sin acentos y con espacios sencillos."""

    text = unicodedata.normalize("NFKD", str(value or ""))
    return " ".join("".join(char for char in text if not unicodedata.combining(char)).lower().split())


def amount(value) -> Decimal | None:
    if value is None or isinstance(value, (bool, date)):
        return None
    try:
        return Decimal(str(value).replace("$", "").replace(",", "").strip()).quantize(CENT)
    except InvalidOperation:
        return None


def _day(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    for pattern in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(value).strip()[:10], pattern).date()
        except ValueError:
            continue
    return None


def _sheets(path: Path | str, preferred: tuple[str, ...] = ()) -> list[tuple[str, list[list]]]:
    """Todas las hojas, o solo las preferidas si el libro tiene alguna."""

    from python_calamine import CalamineError, CalamineWorkbook

    try:
        book = CalamineWorkbook.from_path(str(path))
        names = [name for name in book.sheet_names if plain(name) in preferred] or book.sheet_names
        return [(name, book.get_sheet_by_name(name).to_python()) for name in names]
    except CalamineError as error:
        raise ValueError(f"No se pudo leer {Path(path).name}: {error}") from error


# ----------------------------------------------------------------------
# Visor de nóminas
# ----------------------------------------------------------------------


@dataclass(slots=True)
class PayrollView:
    """Resumen de pagos de nómina de un mes."""

    workers: int
    paid: Decimal
    exempt: Decimal
    isr: Decimal


VIEW_LABELS = {
    "numero de trabajadores por sueldos": "workers",
    "pagos de sueldos": "paid",
    "pagos exentos de sueldos": "exempt",
    "total isr retenido por sueldos": "isr",
}


def find_payroll_view(folder: Path, rfc: str, year: int) -> Path | None:
    """El visor de nóminas más reciente de la empresa en la carpeta."""

    found = list(folder.glob(f"DetalleMensual.{rfc}*{year}*.xlsx")) if folder.is_dir() else []
    return max(found, key=lambda path: path.stat().st_mtime, default=None)


def read_payroll_view(path: Path | str, rfc: str, month: str) -> PayrollView | None:
    """Datos del mes; None si el visor todavía no trae ese mes."""

    path = Path(path)
    year, number = (int(part) for part in month.split("-"))
    years = {int(value) for value in re.findall(r"(?<!\d)20\d\d(?!\d)", path.stem)}
    if years and year not in years:
        raise ValueError(f"{path.name} es de {min(years)} y el mes es de {year}.")
    rows = next((rows for name, rows in _sheets(path) if plain(name) == "detallemensual"), None)
    if rows is None:
        raise ValueError(f"{path.name} no es el visor de nóminas del SAT (falta la hoja DetalleMensual).")
    owners = {str(cell).strip().upper() for row in rows[:12] for cell in row
              if re.fullmatch(r"[A-Z&Ñ]{3,4}\d{6}[A-Z0-9]{3}", str(cell).strip().upper())}
    if rfc.upper() not in owners:
        raise ValueError(f"{path.name} no es de {rfc}" + (f" (es de {', '.join(sorted(owners))})." if owners else "."))

    column = None
    values: dict[str, Decimal] = {}
    for row in rows:
        labels = [plain(cell) for cell in row]
        if column is None:
            if "concepto" in labels and MONTHS[number - 1] in labels:
                column = labels.index(MONTHS[number - 1])
            continue
        key = VIEW_LABELS.get(next((label for label in labels if label), ""))
        if key and key not in values and column < len(row):
            value = amount(row[column])
            if value is not None:
                values[key] = value
    if column is None:
        raise ValueError(f"{path.name} no tiene la tabla de conceptos por mes.")
    if not values.get("paid"):
        return None
    return PayrollView(int(values.get("workers", ZERO)), values["paid"], values.get("exempt", ZERO), values.get("isr", ZERO))


# ----------------------------------------------------------------------
# Auxiliares de Microsip
# ----------------------------------------------------------------------

ACCOUNT = re.compile(r"\d{3}(\.\d+)+")
BANK_SHEETS = ("iva acre", "iva tras", "ret")
"""Hojas de auxiliares del Excel de Bancos."""
CLOSING = re.compile(r"cancel|provision|cierre")

VAT_CHARGED, VAT_CREDIT, VAT_WITHHELD = "iva_cobrado", "iva_acreditable", "iva_retenido"
ISR_FEES, ISR_RESICO, ISR_WAGES, WAGES = "isr_honorarios", "isr_resico", "isr_sueldos", "sueldos"


def account_kind(number: str, name: str) -> str | None:
    """Qué impuesto lleva la cuenta, por su nombre. Las «pendientes de pago» no cuentan."""

    text = plain(name)
    words = set(re.findall(r"[a-z]+", text))
    if number.startswith("603."):
        return WAGES
    if words & {"pte", "pendiente", "pend"}:
        return None
    withheld = any(word.startswith("ret") for word in words)
    if withheld and "isr" in words:
        if any(word.startswith(("sueldo", "salario", "nomina")) for word in words):
            return ISR_WAGES
        if "1.25" in text or "resico" in words:
            return ISR_RESICO
        return ISR_FEES if "10" in text or any(word.startswith(("honorario", "arrenda")) for word in words) else None
    if withheld and "iva" in words:
        return VAT_WITHHELD
    if "iva" in words and "pagado" in words and any(word.startswith("acre") for word in words):
        return VAT_CREDIT
    if "iva" in words and "cobrado" in words and any(word.startswith("traslad") for word in words):
        return VAT_CHARGED
    return None


@dataclass(slots=True)
class Movement:
    account: str
    name: str
    day: date
    policy: str
    text: str
    debit: Decimal
    credit: Decimal
    reference: str = ""
    """Folio de la factura, si el auxiliar lo trae en su columna."""


@dataclass(slots=True)
class Ledger:
    """Movimientos del mes por impuesto, sin las pólizas de cierre ni los pagos al SAT."""

    totals: dict[str, Decimal]
    movements: dict[str, list[Movement]]
    closings: dict[str, Decimal] = field(default_factory=dict)
    """IVA que canceló la póliza de cierre: lo que contabilidad tomó para declarar."""


def effect(kind: str, item: Movement) -> Decimal:
    """Lo que un movimiento suma al impuesto del mes; cero si es el cierre o el pago al SAT."""

    if kind == WAGES:
        return item.debit - item.credit
    if kind == VAT_CREDIT:
        return ZERO if closing(kind, item) else item.debit - item.credit
    if kind == VAT_CHARGED:
        return ZERO if closing(kind, item) else item.credit - item.debit
    return item.credit


def closing(kind: str, item: Movement) -> Decimal:
    """Importe que la póliza de cierre del mes canceló de la cuenta de IVA."""

    amount_ = {VAT_CREDIT: item.credit, VAT_CHARGED: item.debit}.get(kind, ZERO)
    return amount_ if amount_ and item.policy.upper().startswith("D") and CLOSING.search(plain(item.text)) else ZERO


def has_bank_ledger(path: Path | str) -> bool:
    """Si el Excel trae las hojas de auxiliares del archivo de Bancos."""

    from python_calamine import CalamineError, CalamineWorkbook

    try:
        return any(plain(name) in BANK_SHEETS for name in CalamineWorkbook.from_path(str(path)).sheet_names)
    except (CalamineError, OSError):
        return False


def _flat_movements(rows: list[list], header: int) -> list[Movement]:
    """Hoja de Bancos: cada renglón trae su fecha, su cuenta y su factura."""

    labels = [plain(cell) for cell in rows[header]]
    column = {name: labels.index(name) for name in labels if name}
    needed = ("fecha", "cuenta", "nombre", "poliza", "descripcion", "debe", "haber")
    missing = [name for name in needed if name not in column]
    if missing:
        raise ValueError(f"al auxiliar le faltan las columnas {', '.join(missing)}.")

    def text(row: list, name: str) -> str:
        value = row[column[name]] if name in column and column[name] < len(row) else ""
        return str(int(value) if isinstance(value, float) and value.is_integer() else value).strip()

    found = []
    for row in rows[header + 1:]:
        day = _day(row[column["fecha"]]) if row else None
        if day is None:
            continue
        reference = text(row, "folio factura")
        if not reference or reference.upper() == "REVISAR":
            reference = text(row, "referencia")
        found.append(Movement(text(row, "cuenta"), text(row, "nombre"), day, text(row, "poliza"), text(row, "descripcion"),
                              amount(row[column["debe"]]) or ZERO, amount(row[column["haber"]]) or ZERO, reference))
    return found


def _check_owner(path: Path, rows: list[list], company: str) -> None:
    """El auxiliar empieza con el nombre de la empresa: que no se mezclen dos."""

    def words(text: str) -> set[str]:
        return set(re.findall(r"[a-z]{4,}", plain(text)))

    owner = str(rows[0][0]).strip() if rows and rows[0] else ""
    if company and words(owner) and not words(owner) & words(company):
        raise ValueError(f"{path.name} es de {owner}, no de {company}.")


def read_movements(path: Path | str, company: str = "") -> list[Movement]:
    path = Path(path)
    found: list[Movement] = []
    recognized = False
    for sheet, rows in _sheets(path, BANK_SHEETS):
        header = next((index for index, row in enumerate(rows[:15])
                       if {"fecha", "cuenta", "debe", "haber"} <= {plain(cell) for cell in row}), None)
        if header is not None:
            _check_owner(path, rows, company)
            try:
                found += _flat_movements(rows, header)
            except ValueError as error:
                raise ValueError(f"{path.name}, hoja «{sheet}»: {error}") from error
            recognized = True
            continue
        columns = None
        account = name = ""
        for row in rows:
            labels = [plain(cell) for cell in row]
            if {"cuenta", "debe", "haber"} <= set(labels):
                columns = labels.index("cuenta"), labels.index("nombre") if "nombre" in labels else 1, labels.index("debe"), labels.index("haber")
                recognized = True
                continue
            if columns is None or not row:
                continue
            first, names, debit, credit = columns
            cell = str(row[first]).strip()
            if ACCOUNT.fullmatch(cell):
                account, name = cell, str(row[names]).strip()
                continue
            day = _day(row[first])
            if day is None or not account:
                continue
            texts = [str(value).strip() for value in row[first + 1:debit] if isinstance(value, str) and value.strip()]
            found.append(Movement(account, name, day, texts[0] if texts else "", texts[-1] if len(texts) > 1 else "",
                                  amount(row[debit]) or ZERO, amount(row[credit]) or ZERO))
    if not recognized:
        raise ValueError(f"{path.name} no es un reporte de «Mayores y auxiliares» de Microsip (faltan Cuenta, Debe y Haber).")
    return found


def read_ledger(paths: list[Path | str], month: str, company: str = "") -> Ledger:
    """Junta los auxiliares. Una cuenta que viene en dos archivos se toma una sola vez."""

    accounts: dict[str, list[Movement]] = {}
    available: set[str] = set()
    for path in paths:
        movements = read_movements(path, company)
        in_month = [item for item in movements if f"{item.day:%Y-%m}" == month]
        by_account: dict[str, list[Movement]] = {}
        for item in in_month:
            by_account.setdefault(item.account, []).append(item)
        for account, items in by_account.items():
            if len(items) > len(accounts.get(account, [])):
                accounts[account] = items
        if in_month:
            # La cuenta viene en el reporte aunque no tenga movimientos en el mes: vale cero.
            available |= {kind for item in movements if (kind := account_kind(item.account, item.name))}
    totals = {kind: ZERO for kind in available}
    detail: dict[str, list[Movement]] = {}
    closings: dict[str, Decimal] = {}
    for account, items in accounts.items():
        kind = account_kind(account, items[0].name)
        if kind is None:
            continue
        detail.setdefault(kind, []).extend(items)
        for item in items:
            totals[kind] += effect(kind, item)
            if closed := closing(kind, item):
                closings[kind] = closings.get(kind, ZERO) + closed
    return Ledger(totals, detail, closings)
