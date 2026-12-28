"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/payroll_excel.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Reporte de nóminas: un renglón por CFDI de nómina (TipoDeComprobante
    "N") con datos del recibo, del empleado y cada percepción, deducción y
    otro pago en su propia columna. Hojas «Nominas», «Validaciones» y
    «Catalogos».

    Replica C:\\Nominas\\extractor_datos_nomina_xml.py: mismas columnas,
    mismo orden, mismos valores y mismas validaciones, más las columnas
    «Total Gravados», «Total Exentos» y «Total Perce» del reporte de ejemplo.
    Aquí se elige el periodo (por la fecha del CFDI) y la empresa.

    A diferencia del .py: lee también CFDI 3.3 (nóminas de 2022 y 2023) y, si
    un recibo repite un concepto o el ISR en varios renglones, los suma.
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from lxml import etree
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

NS = {
    "nomina12": "http://www.sat.gob.mx/nomina12",
    "tfd": "http://www.sat.gob.mx/TimbreFiscalDigital",
}

DEPARTMENTS = {
    "MATAMOROS": "TORREON",
    "MATAMOROS II": "TORREON",
    "PIL POPULAR": "TORREON",
    "PIL CITRA": "TORREON",
    "PORVENIR": "TORREON",
    "PIL ADMVO": "TORREON",
    "WC": "TORREON",
    "WRANGLER LA ROSITA": "TORREON",
    "CLARIOS": "TORREON",
    "INTERGAN": "TORREON",
    "CHIHUAHUA": "TORREON",
    "RAMOS 2": "SALTILLO",
    "ARTEAGA": "SALTILLO",
    "RAMOS 1": "SALTILLO",
    "SALTILLO": "SALTILLO",
    "ROD": "SALTILLO",
    "CH NOVA 2": "CHIHUAHUA",
    "AMERICAS": "CHIHUAHUA",
    "MEOQUI": "CHIHUAHUA",
    "NOVA 1": "CHIHUAHUA",
}

MONTHS = {1: "ene", 2: "feb", 3: "mar", 4: "abr", 5: "may", 6: "jun",
          7: "jul", 8: "ago", 9: "sep", 10: "oct", 11: "nov", 12: "dic"}

MAIN_COLUMNS = [
    "Fecha", "UUID", "RFC Receptor", "Nombre Receptor", "Tipo Nomina", "Fecha de Pago", "Mes",
    "Fecha Inicial Pago", "Fecha Final Pago", "SubTotal", "Descuento", "Total", "ISR XML",
    "Departamento", "Ciudad",
]

# Columnas de texto: las demás son importes (las que faltan valen 0.00).
TEXT_COLUMNS = set(MAIN_COLUMNS[:9]) | {"Departamento", "Ciudad", "Num Empleado", "CURP", "Archivo XML"}

VALIDATION_COLUMNS = ["UUID", "RFC", "Empleado", "Tipo Error", "Descripcion"]

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)


def _number(value) -> float:
    if not value:
        return 0.00
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.00


def _first(root, path: str, attribute: str, default: str = "") -> str:
    nodes = root.xpath(path, namespaces=NS)
    return nodes[0].get(attribute, default) if nodes else default


def city(department: str) -> str:
    return DEPARTMENTS.get(str(department or "").strip().upper(), "NO ENCONTRADO")


def read_payroll(path: Path, content: bytes | None = None) -> dict | None:
    """Datos de un XML de nómina, o None si no es nómina."""

    root = etree.fromstring(content if content is not None else path.read_bytes(), _PARSER)
    if root.get("TipoDeComprobante", "") != "N":
        return None

    department = _first(root, ".//nomina12:Receptor", "Departamento")
    payment_date = _first(root, ".//nomina12:Nomina", "FechaPago")
    try:
        month = MONTHS.get(datetime.strptime(payment_date, "%Y-%m-%d").month, "") if payment_date else ""
    except ValueError:
        month = ""

    isr = root.xpath('.//nomina12:Deduccion[@TipoDeduccion="002"]', namespaces=NS)
    receiver = root.find("{*}Receptor")  # el espacio de nombres cambia entre CFDI 3.3 y 4.0
    receiver = {} if receiver is None else receiver

    def add(name: str, value: float) -> None:
        data[name] = round(data.get(name, 0.00) + value, 2)

    data = {
        "Fecha": root.get("Fecha", ""),
        "UUID": _first(root, ".//tfd:TimbreFiscalDigital", "UUID"),
        "RFC Receptor": receiver.get("Rfc", ""),
        "Nombre Receptor": receiver.get("Nombre", ""),
        "Tipo Nomina": _first(root, ".//nomina12:Nomina", "TipoNomina"),
        "Fecha de Pago": payment_date,
        "Mes": month,
        "Fecha Inicial Pago": _first(root, ".//nomina12:Nomina", "FechaInicialPago"),
        "Fecha Final Pago": _first(root, ".//nomina12:Nomina", "FechaFinalPago"),
        "SubTotal": _number(root.get("SubTotal", "")),
        "Descuento": _number(root.get("Descuento", "")),
        "Total": _number(root.get("Total", "")),
        "ISR XML": round(sum((_number(item.get("Importe")) for item in isr), 0.00), 2),
        "Departamento": department,
        "Ciudad": city(department),
        "Num Empleado": _first(root, ".//nomina12:Receptor", "NumEmpleado"),
        "CURP": _first(root, ".//nomina12:Receptor", "Curp"),
        "Archivo XML": path.name,
        "Total Percepciones": _number(_first(root, ".//nomina12:Nomina", "TotalPercepciones")),
        "Total Deducciones": _number(_first(root, ".//nomina12:Nomina", "TotalDeducciones")),
        "Total Otros Pagos": _number(_first(root, ".//nomina12:Nomina", "TotalOtrosPagos")),
        "TotalImpuestosRetenidosDed": _number(
            _first(root, ".//nomina12:Deducciones", "TotalImpuestosRetenidos")
        ),
    }

    # Totales que en el ejemplo se agregaron a mano en Excel: suma de todas
    # las percepciones gravadas, de las exentas y de ambas.
    data["Total Gravados"] = 0.00
    data["Total Exentos"] = 0.00
    data["Total Perce"] = 0.00

    for item in root.xpath(".//nomina12:Percepcion", namespaces=NS):
        concept = item.get("Concepto", "Sin concepto")
        taxed = _number(item.get("ImporteGravado", "0.00"))
        exempt = _number(item.get("ImporteExento", "0.00"))
        data["Total Gravados"] += taxed
        data["Total Exentos"] += exempt
        data["Total Perce"] += taxed + exempt
        add(f"PER - {concept} - Total", taxed + exempt)
        add(f"PER - {concept} - Gravado", taxed)
        add(f"PER - {concept} - Exento", exempt)

    for item in root.xpath(".//nomina12:Deduccion", namespaces=NS):
        add(f"DED - {item.get('Concepto', 'Sin concepto')}", _number(item.get("Importe", "0.00")))

    for item in root.xpath(".//nomina12:OtroPago", namespaces=NS):
        concept = item.get("Concepto", "Sin concepto")
        add(f"OP - {concept}", _number(item.get("Importe", "0.00")))
        subsidy = _first(item, ".//nomina12:SubsidioAlEmpleo", "SubsidioCausado")
        if subsidy:
            add(f"OP - {concept} - SubsidioCausado", _number(subsidy))

    for name in ("Total Gravados", "Total Exentos", "Total Perce"):
        data[name] = round(data[name], 2)
    return data


@dataclass(slots=True)
class PayrollResult:
    rows: list[dict] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    validations: list[dict] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    xml_count: int = 0
    copies: list[str] = field(default_factory=list)
    """Archivos con un folio que ya se había leído (copias del mismo CFDI)."""


def _in_period(value: str, start: date | None, end: date | None) -> bool:
    if start is None and end is None:
        return True
    try:
        day = datetime.fromisoformat(value[:19]).date()
    except ValueError:
        return False
    return (start is None or day >= start) and (end is None or day <= end)


def _files(folder: Path, start: date | None, end: date | None) -> list[Path]:
    """
    XML a revisar. En las carpetas de la app (una por mes, AAAA-MM, según la
    fecha del CFDI) solo se leen los meses del periodo; en otra carpeta, todo.
    """

    months = [
        child for child in folder.iterdir()
        if child.is_dir() and len(child.name) == 7 and child.name[4] == "-" and child.name[:4].isdigit()
    ] if folder.is_dir() else []
    if months and (start or end):
        first = f"{start:%Y-%m}" if start else "0000-00"
        last = f"{end:%Y-%m}" if end else "9999-99"
        chosen = [child for child in months if first <= child.name <= last]
        # Solo los XML del mes (no subcarpetas como «Error» de DM4).
        return sorted(path for child in chosen for path in child.glob("*") if path.suffix.lower() == ".xml")
    return sorted(path for path in folder.rglob("*") if path.suffix.lower() == ".xml")


def _looks_like_uuid(name: str) -> bool:
    return len(name) == 36 and name.count("-") == 4


def collect_payroll(
    folder: Path | str,
    start: date | None = None,
    end: date | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> PayrollResult:
    """Lee todos los XML de la carpeta (y subcarpetas) y junta las nóminas del periodo."""

    result = PayrollResult()
    files = _files(Path(folder), start, end)
    # Primero los archivos que se llaman como su folio; las copias (file_0017.xml…) se omiten.
    files.sort(key=lambda path: (not _looks_like_uuid(path.stem), path.name.lower()))
    seen: set[str] = set()
    for number, path in enumerate(files, start=1):
        result.xml_count += 1
        try:
            content = path.read_bytes()
            # Descarte rápido: si no dice que es nómina, no se analiza.
            if b'TipoDeComprobante="N"' not in content and b"TipoDeComprobante='N'" not in content:
                data = None
            else:
                data = read_payroll(path, content)
        except (OSError, etree.XMLSyntaxError) as error:
            result.errors.append((str(path), str(error)))
            continue
        if data and _in_period(data["Fecha"], start, end):
            key = data["UUID"].upper()
            if key and key in seen:
                result.copies.append(path.name)
                continue
            seen.add(key)
            result.rows.append(data)
        if progress and number % 200 == 0:
            progress(number, len(files))

    # Columnas como las arma el .py: las principales y luego las demás en el
    # orden en que aparecen.
    others: dict[str, None] = {}
    for row in result.rows:
        for name in row:
            if name not in MAIN_COLUMNS:
                others[name] = None
    result.columns = MAIN_COLUMNS + list(others)
    for row in result.rows:
        for name in result.columns:
            if name not in row:
                row[name] = "" if name in TEXT_COLUMNS else 0.00
    result.validations = validations(result.rows)
    return result


def validations(rows: list[dict]) -> list[dict]:
    """Las mismas revisiones del .py, en el mismo orden."""

    found = []

    def add(row, kind: str, description: str, rfc: str | None = None) -> None:
        found.append({
            "UUID": row["UUID"],
            "RFC": row["RFC Receptor"] if rfc is None else rfc,
            "Empleado": row["Nombre Receptor"],
            "Tipo Error": kind,
            "Descripcion": description,
        })

    counts: dict[str, int] = {}
    for row in rows:
        counts[row["UUID"]] = counts.get(row["UUID"], 0) + 1
    for row in rows:
        if counts[row["UUID"]] > 1:
            add(row, "UUID DUPLICADO", "UUID repetido")

    for row in rows:
        rfc = str(row["RFC Receptor"]).strip()
        if len(rfc) not in (12, 13):
            add(row, "RFC INVALIDO", "Longitud RFC incorrecta", rfc=rfc)

    for row in rows:
        curp = str(row["CURP"]).strip()
        if curp and len(curp) != 18:
            add(row, "CURP INVALIDO", "CURP incorrecto")

    for row in rows:
        computed = round(row["SubTotal"] - row["Descuento"], 2)
        if round(row["Total"], 2) != computed:
            add(row, "TOTAL DESCUADRADO", f"Total XML: {row['Total']} vs Calculado: {computed}")

    for row in rows:
        isr_xml = round(row["ISR XML"], 2)
        isr_total = round(row["TotalImpuestosRetenidosDed"], 2)
        if isr_xml != isr_total:
            add(row, "ISR INCONSISTENTE", f"ISR XML: {isr_xml} vs Retenido: {isr_total}")

    return found


def _style(sheet, error_rows: bool = False) -> None:
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    error_fill = PatternFill(start_color="FF9999", end_color="FF9999", fill_type="solid")

    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font

    for cells in sheet.columns:
        longest = max(len(str(cell.value)) for cell in cells)
        sheet.column_dimensions[cells[0].column_letter].width = min(longest + 3, 50)

    if error_rows:
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.fill = error_fill


def write_excel(result: PayrollResult, output: Path | str) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()

    sheet = book.active
    sheet.title = "Nominas"
    sheet.append(result.columns)
    for row in result.rows:
        sheet.append([row[name] for name in result.columns])
    _style(sheet)

    sheet = book.create_sheet("Validaciones")
    sheet.append(VALIDATION_COLUMNS)
    for item in result.validations:
        sheet.append([item[name] for name in VALIDATION_COLUMNS])
    _style(sheet, error_rows=True)

    sheet = book.create_sheet("Catalogos")
    sheet.append(["Departamento", "Ciudad"])
    for department, name in DEPARTMENTS.items():
        sheet.append([department, name])
    _style(sheet)

    if result.errors:
        sheet = book.create_sheet("Errores")
        sheet.append(["Archivo XML", "Error"])
        for path, message in result.errors:
            sheet.append([path, message])
        _style(sheet)

    book.save(output)
    book.close()
    return output
