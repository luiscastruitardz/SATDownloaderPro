"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_xml_builder.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from html import escape

from sat.request_manager import DownloadParameters


class RequestXmlBuilder:
    """Construye el XML de una solicitud de descarga SAT."""

    def build(self, parameters: DownloadParameters) -> str:
        """Genera el XML de consulta."""

        return f"""<des:SolicitaDescarga>
    <des:solicitud>
        <des:TipoSolicitud>{escape(parameters.document_type.value)}</des:TipoSolicitud>
        <des:FechaInicial>{escape(parameters.start_date)}</des:FechaInicial>
        <des:FechaFinal>{escape(parameters.end_date)}</des:FechaFinal>
        <des:RfcEmisor>{escape(parameters.rfc_emisor)}</des:RfcEmisor>
        <des:RfcReceptor>{escape(parameters.rfc_receptor)}</des:RfcReceptor>
    </des:solicitud>
</des:SolicitaDescarga>"""