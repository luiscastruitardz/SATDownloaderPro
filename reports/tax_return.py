"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/tax_return.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Lee el PDF de una declaración presentada en el SAT:

    - Declaración provisional o definitiva (ISR, IVA, retenciones). Además
      de lo declarado, el PDF trae el prellenado del SAT: lo que sumó de las
      facturas emitidas y recibidas.
    - Declaración de una hoja con claves R (por ejemplo R14 ISR RETENCIONES
      POR SERVICIOS PROFESIONALES).

    El acuse no sirve: solo trae los importes a pagar.
===============================================================================
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from reports.diot import MONTHS, _read_json, _write_json

VAT, VAT_WITHHELD, WAGES = "IVA", "IVA retenciones", "ISR sueldos"
SECTIONS = {
    "IMPUESTO AL VALOR AGREGADO. PERSONAS MORALES": VAT,
    "IMPUESTO AL VALOR AGREGADO": VAT,
    "IVA RETENCIONES": VAT_WITHHELD,
    "ISR RETENCIONES POR SALARIOS": WAGES,
}
TITLE = "DECLARACION PROVISIONAL O DEFINITIVA DE IMPUESTOS FEDERALES"
NUMBER = r"(-?[\d,]+)(?![\d.%])"

# Renglón declarado -> clave. Se toma la primera vez que aparece con importe.
DECLARED = {
    VAT: {
        "cobrado_16": "VALOR DE LOS ACTOS O ACTIVIDADES GRAVADOS A LA TASA DEL 16%",
        "cobrado_0": "VALOR DE LOS ACTOS O ACTIVIDADES GRAVADOS A LA TASA DEL 0% OTROS",
        "cobrado_exento": "VALOR DE LOS ACTOS O ACTIVIDADES POR LOS QUE NO SE DEBA PAGAR EL IMPUESTO (EXENTOS)",
        "cobrado_no_objeto": "VALOR DE LOS ACTOS O ACTIVIDADES NO OBJETO DEL IMPUESTO",
        "iva_cobrado": "IVA A CARGO A LA TASA DEL 16%",
        "pagado_16": "TOTAL DE LOS ACTOS O ACTIVIDADES PAGADOS A LA TASA DEL 16% DE IVA",
        "pagado_8": "TOTAL DE LOS ACTOS O ACTIVIDADES PAGADOS SUJETOS AL ESTIMULO DE LA REGION FRONTERIZA",
        "pagado_0": "TOTAL DE LOS DEMAS ACTOS O ACTIVIDADES PAGADOS A LA TASA DEL 0% DE IVA",
        "pagado_exento": "TOTAL DE LOS ACTOS O ACTIVIDADES PAGADOS POR LOS QUE NO SE PAGARA EL IVA (EXENTOS)",
        "iva_acreditable": "TOTAL DE IVA ACREDITABLE",
        "iva_retenido_clientes": "IVA RETENIDO",
        "saldo_aplicado": "ACREDITAMIENTO DEL SALDO A FAVOR DE PERIODOS ANTERIORES (SIN EXCEDER DE LA CANTIDAD A CARGO)",
        "iva_a_cargo": "IMPUESTO A CARGO",
        "iva_a_favor": "IMPUESTO A FAVOR",
    },
    WAGES: {
        "trabajadores": "NUMERO DE TRABAJADORES POR SUELDOS",
        "sueldos": "PAGOS DE SUELDOS",
        "sueldos_exentos": "PAGOS EXENTOS DE SUELDOS",
        "isr_sueldos": "ISR RETENIDO POR SUELDOS DE ACUERDO A LOS REGISTROS DEL CONTRIBUYENTE",
    },
}

# Prellenado del SAT: clave -> (renglón de facturas, renglón de pagos).
PREFILLED = {
    "cobrado_16": ("BASE IVA 16% DE FACTURAS? EMITIDAS DE TIPO INGRESO", "BASE IVA 16% DE FACTURAS? EMITIDAS DE TIPO PAGO"),
    "cobrado_0": ("BASE IVA 0% DE FACTURAS? EMITIDAS DE TIPO INGRESO", "BASE IVA 0% DE FACTURAS? EMITIDAS DE TIPO PAGO"),
    "cobrado_exento": ("BASE IVA EXENTO DE FACTURAS? EMITIDAS DE TIPO INGRESO", "BASE IVA EXENTO DE FACTURAS? EMITIDAS DE TIPO PAGO"),
    "cobrado_no_objeto": ("BASE IVA NO OBJETO DE FACTURAS? EMITIDAS DE TIPO INGRESO", "BASE IVA NO OBJETO DE FACTURAS? EMITIDAS DE TIPO PAGO"),
    "iva_cobrado": ("IVA 16% DE FACTURAS? EMITIDAS DE TIPO INGRESO", "IVA 16% DE FACTURAS? EMITIDAS DE TIPO PAGO"),
    "pagado_16": ("BASE IVA 16% DE FACTURAS? RECIBIDAS DE TIPO INGRESO", "BASE IVA 16% DE FACTURAS? RECIBIDAS DE TIPO PAGO"),
    "pagado_8": ("BASE IVA 8% DE FACTURAS? RECIBIDAS DE TIPO INGRESO", "BASE IVA 8% DE FACTURAS? RECIBIDAS DE TIPO PAGO"),
    "pagado_0": ("BASE IVA 0% DE FACTURAS? RECIBIDAS DE TIPO INGRESO", "BASE IVA 0% DE FACTURAS? RECIBIDAS DE TIPO PAGO"),
    "pagado_exento": ("EXENTOS DE FACTURAS? RECIBIDAS DE TIPO INGRESO", "EXENTOS DE FACTURAS? RECIBIDAS DE TIPO PAGO"),
    "iva_acreditable": ("IVA 16% DE FACTURAS? RECIBIDAS DE TIPO INGRESO", "IVA 16% DE FACTURAS? RECIBIDAS DE TIPO PAGO"),
    "iva_acreditable_8": ("IVA 8% DE FACTURAS? RECIBIDAS DE TIPO INGRESO", "IVA 8% DE FACTURAS? RECIBIDAS DE TIPO PAGO"),
    "iva_retenido_clientes": ("IVA RETENIDO DE FACTURAS? EMITIDAS DE TIPO INGRESO", "IVA RETENIDO DE FACTURAS? EMITIDAS DE TIPO PAGO"),
}
REQUIRED = {VAT: ("cobrado_16", "iva_cobrado", "pagado_16", "iva_acreditable"), WAGES: ("sueldos", "isr_sueldos")}


@dataclass(slots=True)
class TaxReturn:
    rfc: str
    month: str
    kind: str
    """Normal o complementaria."""
    operation: str
    presented: str
    """Fecha y hora ISO."""
    sections: list[str] = field(default_factory=list)
    declared: dict[str, str] = field(default_factory=dict)
    prefilled: dict[str, list[str]] = field(default_factory=dict)
    """Clave -> [facturas, pagos], en pesos."""
    counts: dict[str, list[int]] = field(default_factory=dict)
    """Vigentes según el SAT: emitidas y recibidas -> [facturas, documentos pagados]."""
    file: str = ""

    def get(self, key: str) -> Decimal | None:
        return Decimal(self.declared[key]) if key in self.declared else None

    def sat(self, key: str) -> Decimal | None:
        values = self.prefilled.get(key)
        return sum((Decimal(value) for value in values), Decimal("0")) if values else None


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(char for char in text if not unicodedata.combining(char)).upper()


def pdf_pages(path: Path | str) -> list[str]:
    from PySide6.QtPdf import QPdfDocument

    document = QPdfDocument()
    try:
        if document.load(str(path)) != QPdfDocument.Error.None_:
            raise ValueError(f"{Path(path).name} no se pudo abrir como PDF.")
        return [document.getAllText(page).text() for page in range(document.pageCount())]
    finally:
        document.close()


def read_return(path: Path | str) -> TaxReturn:
    result = parse_return(pdf_pages(path))
    result.file = Path(path).name
    return result


def parse_return(pages: list[str]) -> TaxReturn:
    texts = [[" ".join(line.split()) for line in _plain(page).splitlines() if line.strip()] for page in pages]
    everything = " ".join(line for lines in texts for line in lines)
    if "ACUSE DE RECIBO" in everything or "INFORMACION REGISTRADA DE PAGOS" in everything:
        raise ValueError("Es el acuse: cargue el PDF de la declaración, que trae los renglones de IVA y retenciones.")
    if TITLE not in everything:
        raise ValueError("No es una declaración provisional o definitiva del SAT, o el PDF es una imagen escaneada.")
    return _parse_short(everything) if re.search(r"\bR\d+ ISR ", everything) else _parse_full(texts, everything)


def _search(pattern: str, text: str, what: str) -> re.Match:
    found = re.search(pattern, text)
    if not found:
        raise ValueError(f"No se encontró {what} en la declaración.")
    return found


def _month(name: str, year: str) -> str:
    name = name.lower()
    if name not in MONTHS:
        raise ValueError(f"La declaración es del periodo «{name}», no de un mes.")
    return f"{year}-{MONTHS.index(name) + 1:02d}"


def _presented(text: str) -> str:
    return datetime.strptime(text, "%d/%m/%Y %H:%M").isoformat(timespec="minutes")


def _pesos(text: str) -> str:
    return text.replace(",", "")


def _first(label: str, text: str) -> str | None:
    found = re.search(rf"(?<![A-Z]){label} {NUMBER}", text)
    return _pesos(found[1]) if found else None


def _parse_full(texts: list[list[str]], everything: str) -> TaxReturn:
    rfc = _search(r"RFC: ([A-Z&Ñ]{3,4}\d{6}[A-Z0-9]{3})", everything, "el RFC")[1]
    month = _month(_search(r"PERIODO DE LA DECLARACION: ([A-Z]+)", everything, "el periodo")[1],
                   _search(r"EJERCICIO: (\d{4})", everything, "el ejercicio")[1])
    result = TaxReturn(
        rfc=rfc, month=month,
        kind=_search(r"TIPO DE DECLARACION: ([A-Z ]+?) (?:TIPO DE COMPLEMENTARIA|PERIODICIDAD)", everything, "el tipo de declaración")[1].capitalize(),
        operation=_search(r"NUMERO DE OPERACION: (\d+)", everything, "el número de operación")[1],
        presented=_presented(_search(r"PRESENTACION: (\d\d/\d\d/\d{4} \d\d:\d\d)", everything, "la fecha de presentación")[1]),
    )

    # Cada hoja trae un encabezado (al inicio o, en las más antiguas, al final) cuyo segundo
    # renglón dice de qué impuesto es. Un renglón puede cortarse entre hojas, por eso se
    # juntan sin encabezados ni pies.
    bodies: dict[str, list[str]] = {}
    for lines in texts:
        start = next((index for index, line in enumerate(lines) if line == TITLE), None)
        section = SECTIONS.get(lines[start + 1]) if start is not None and start + 1 < len(lines) else None
        if section is None:
            continue
        end = next((index for index in range(start, len(lines)) if "NUMERO DE OPERACION:" in lines[index]), start + 1)
        body_lines = lines[:start] + lines[end + 1:]
        bodies.setdefault(section, []).extend(line for line in body_lines if not re.fullmatch(r"HOJA \d+ DE \d+", line))
    for section, lines in bodies.items():
        body = " ".join(lines)
        result.sections.append(section)
        for key, label in DECLARED.get(section, {}).items():
            value = _first(re.escape(label), body)
            if value is not None:
                result.declared[key] = value
        missing = [DECLARED[section][key].capitalize() for key in REQUIRED.get(section, ()) if key not in result.declared]
        if missing:
            raise ValueError(f"No se pudo leer de la declaración: {'; '.join(missing)}.")
        if section == VAT:
            _prefilled(result, body, MONTHS[int(month[5:]) - 1].upper())
        elif section == VAT_WITHHELD:
            total = re.search(rf"TOTAL {NUMBER} {NUMBER} {NUMBER}", body)
            if total:
                for index, key in enumerate(("retencion_iva_base", "retencion_iva_trasladado", "iva_retenido"), start=1):
                    result.declared[key] = _pesos(total[index])
            else:
                result.declared["iva_retenido"] = _first("A CARGO", body) or "0"
    if not result.sections:
        raise ValueError("La declaración no incluye IVA, retenciones de IVA ni ISR por salarios.")
    return result


def _prefilled(result: TaxReturn, body: str, month_name: str) -> None:
    for key, labels in PREFILLED.items():
        values = []
        for label in labels:
            # «IVA 16% DE…» también es el final de «BASE IVA 16% DE…».
            prefix = r"(?<!BASE )" if label.startswith("IVA") else ""
            values.append(_first(prefix + label, body))
        if None not in values:
            result.prefilled[key] = values
    for side in ("EMITIDAS", "RECIBIDAS"):
        counts = []
        for kind in ("INGRESO", "PAGO"):
            found = re.search(rf"SUMA DE FACTURAS {side} DE TIPO {kind}.*?{month_name} ([\d,]+) ([\d,]+) ", body)
            counts.append(int(_pesos(found[2])) if found else 0)
        result.counts[side.lower()] = counts


def _parse_short(text: str) -> TaxReturn:
    """Declaración de una hoja: uno o varios conceptos con clave R."""

    period = _search(r"EJERCICIO (\d{4}) PERIODO ([A-Z]+)", text, "el periodo")
    result = TaxReturn(
        rfc=_search(r"RFC ([A-Z&Ñ]{3,4}\d{6}[A-Z0-9]{3})", text, "el RFC")[1],
        month=_month(period[2], period[1]),
        kind=_search(r"TIPO DE DECLARACION ([A-Z]+)", text, "el tipo de declaración")[1].capitalize(),
        operation=_search(r"NUMERO DE OPERACION (\d+)", text, "el número de operación")[1],
        presented=_presented(_search(r"PRESENTACION (\d\d/\d\d/\d{4} \d\d:\d\d)", text, "la fecha de presentación")[1]),
    )
    parts = re.split(r"\b(R\d+ ISR .*?) A CARGO ", text)
    for name, body in zip(parts[1::2], parts[2::2]):
        value = re.match(NUMBER, body)
        if value is None:
            continue
        key = ("isr_arrendamiento" if "ARRENDAMIENTO" in name else "isr_resico" if "CONFIANZA" in name
               else "isr_honorarios" if "SERVICIOS PROFESIONALES" in name else "isr_sueldos" if "SALARIOS" in name else "")
        if key:
            result.sections.append(name.capitalize())
            result.declared[key] = _pesos(value[1])
    if not result.sections:
        raise ValueError("La declaración no trae retenciones de ISR que la app reconozca.")
    return result


# ----------------------------------------------------------------------
# Declaraciones guardadas del mes
# ----------------------------------------------------------------------


def _store(folder: Path, month: str) -> Path:
    return folder / month / "declaraciones.json"


def save_return(item: TaxReturn, folder: Path) -> None:
    data = _read_json(_store(folder, item.month))
    data[item.operation] = asdict(item)
    _write_json(_store(folder, item.month), data)


def load_returns(folder: Path, month: str) -> list[TaxReturn]:
    """Las cargadas para el mes, de la primera a la última presentada."""

    return sorted((TaxReturn(**item) for item in _read_json(_store(folder, month)).values()), key=lambda item: item.presented)


def remove_returns(folder: Path, month: str) -> None:
    _store(folder, month).unlink(missing_ok=True)


def merged(returns: list[TaxReturn]) -> TaxReturn | None:
    """Lo vigente del mes: en cada impuesto manda la última declaración presentada."""

    if not returns:
        return None
    last = returns[-1]
    result = TaxReturn(last.rfc, last.month, last.kind, ", ".join(item.operation for item in returns), last.presented,
                       file=", ".join(item.file for item in returns))
    for item in returns:
        for section in item.sections:
            # Una complementaria reemplaza completo el impuesto que vuelve a declarar.
            for key in DECLARED.get(section, {}):
                result.declared.pop(key, None)
            if section not in result.sections:
                result.sections.append(section)
        result.declared.update(item.declared)
        result.prefilled.update(item.prefilled)
        result.counts.update(item.counts)
    return result
