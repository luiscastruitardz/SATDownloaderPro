"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/soap_xml.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Lectura segura de las respuestas SOAP del SAT.

    El SAT entrega la mayoría de los datos como atributos (CodEstatus,
    Mensaje, IdSolicitud, EstadoSolicitud...) y algunos como elementos
    (IdsPaquetes, Paquete, AutenticaResult). Estas funciones buscan por
    nombre local, sin importar el namespace, primero en atributos y
    después en elementos.
===============================================================================
"""

from __future__ import annotations

from lxml import etree

_PARSER = etree.XMLParser(
    resolve_entities=False,
    no_network=True,
    huge_tree=True,  # los paquetes llegan en Base64 dentro del XML
    remove_blank_text=False,
)


def parse(xml_text: str) -> etree._Element | None:
    """Convierte el texto en XML; devuelve None si no es XML válido."""

    if not xml_text or not xml_text.strip():
        return None

    try:
        return etree.fromstring(xml_text.strip().encode("utf-8"), _PARSER)
    except etree.XMLSyntaxError:
        return None


def _local(tag: object) -> str:
    if not isinstance(tag, str):
        return ""

    return etree.QName(tag).localname.lower()


def find_value(root: etree._Element, name: str) -> str:
    """Valor de un atributo o, si no existe, el texto de un elemento."""

    wanted = name.lower()

    for element in root.iter():
        for attribute, value in element.attrib.items():
            if _local(attribute) == wanted:
                return value.strip()

    for element in root.iter():
        if _local(element.tag) == wanted:
            return (element.text or "").strip()

    return ""


def find_values(root: etree._Element, name: str) -> list[str]:
    """Texto de todos los elementos con ese nombre."""

    wanted = name.lower()

    return [
        (element.text or "").strip()
        for element in root.iter()
        if _local(element.tag) == wanted and (element.text or "").strip()
    ]


def fault_message(xml_text: str) -> str:
    """Mensaje de un SOAP Fault, si lo hay."""

    root = parse(xml_text)

    if root is None:
        return ""

    for name in ("faultstring", "Text", "Message"):
        values = find_values(root, name)
        if values:
            return values[0]

    return ""
