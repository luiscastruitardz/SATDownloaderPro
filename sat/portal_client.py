"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/portal_client.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Cliente del portal "Factura electrónica" del SAT (portalcfdi), el mismo
    que se usa en el navegador: entrar con RFC, contraseña CIEC y captcha,
    consultar emitidos o recibidos por fecha y bajar cada XML.

    Es más rápido que el servicio web para periodos cortos (un día), porque
    no hay que esperar a que el SAT arme paquetes.

    El flujo sigue al de la librería de código abierto phpcfdi/cfdi-sat-scraper
    (licencia MIT), reescrito en Python.

    El captcha lo escribe la persona: la app solo lo muestra.
===============================================================================
"""

from __future__ import annotations

import base64
import re
import ssl
import time as clock
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Callable

import requests
from lxml import html as lxml_html
from requests.adapters import HTTPAdapter
from urllib.parse import urljoin, urlsplit

from models.enums import DownloadDirection

PORTAL = "https://portalcfdi.facturaelectronica.sat.gob.mx/"
CONSULTA_RECEPTOR = PORTAL + "ConsultaReceptor.aspx"
CONSULTA_EMISOR = PORTAL + "ConsultaEmisor.aspx"
LOGOUT = PORTAL + "logout.aspx"
LOGIN = "https://cfdiau.sat.gob.mx/nidp/app/login?id=SATUPCFDiCon&sid=0&option=credential&sid=0"

PORTAL_HOST = "portalcfdi.facturaelectronica.sat.gob.mx"
LOGIN_HOST = "cfdiau.sat.gob.mx"

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0"

# El portal muestra como máximo 500 renglones por consulta.
MAX_ROWS = 500

# Conectar, esperar respuesta. Con el portal saturado, Windows logra conectar
# apenas después de los 15 segundos: con 15 se perdían esas conexiones.
TIMEOUT = (22, 45)

# Segundos de pausa antes de cada reintento (cinco intentos en total).
RETRY_PAUSES = (5, 10, 20, 30)

CAPTIONS = {
    "uuid": "Folio Fiscal",
    "issuer_rfc": "RFC Emisor",
    "issuer_name": "Nombre o Razón Social del Emisor",
    "receiver_rfc": "RFC Receptor",
    "receiver_name": "Nombre o Razón Social del Receptor",
    "issued_at": "Fecha de Emisión",
    "certified_at": "Fecha de Certificación",
    "total": "Total",
    "effect": "Efecto del Comprobante",
    "status": "Estado del Comprobante",
    "pac": "PAC que Certificó",
    "cancelled_at": "Fecha de Cancelación",
}

_XML_LINK = re.compile(r"AccionCfdi\('([^']*)'\s*,\s*'Recuperacion'\)")
_AJAX_KEYS = ("__EVENTTARGET", "__EVENTARGUMENT", "__LASTFOCUS", "__VIEWSTATE")


class PortalError(RuntimeError):
    """El portal respondió algo inesperado."""


class PortalLoginError(PortalError):
    """RFC, contraseña CIEC o captcha incorrectos."""


class PortalUnavailable(PortalError):
    """El SAT no respondió después de todos los reintentos."""


class PortalStopped(RuntimeError):
    """La persona presionó «Detener» mientras se reintentaba."""


class PortalSessionExpired(PortalError):
    """La sesión del portal terminó: hay que volver a entrar."""


@dataclass(slots=True)
class PortalRow:
    uuid: str
    issuer_rfc: str
    issuer_name: str
    receiver_rfc: str
    receiver_name: str
    issued_at: datetime | None
    total: str
    effect: str
    status: str
    xml_url: str
    pac: str = ""
    certified_at: datetime | None = None
    cancelled_at: datetime | None = None

    @property
    def cancelled(self) -> bool:
        return self.status.strip().lower().startswith("cancelado")


# ----------------------------------------------------------------------
# Lectura de páginas
# ----------------------------------------------------------------------


def _document(page: str):
    return lxml_html.fromstring(page.replace("charset=utf-16", "charset=utf-8") or "<html/>")


def form_inputs(page: str, exclude: tuple[str, ...] = ()) -> dict[str, str]:
    """
    Campos que el navegador mandaría al enviar los formularios de la página:
    inputs (sin botones; radios y casillas solo si están marcados) y selects
    con su opción elegida.
    """

    patterns = [re.compile(item) for item in exclude]
    values: dict[str, str] = {}

    for element in _document(page).iter("input", "select"):
        name = element.get("name")
        if not name or any(pattern.search(name) for pattern in patterns):
            continue

        if element.tag == "select":
            chosen = element.xpath("./option[@selected]") or []
            values[name] = chosen[0].get("value", chosen[0].text_content()) if chosen else ""
            continue

        kind = (element.get("type") or "text").lower()
        if kind in ("submit", "reset", "button", "image"):
            continue
        if kind in ("radio", "checkbox") and element.get("checked") is None:
            continue
        values[name] = element.get("value", "")

    return values


def captcha_image(page: str) -> bytes:
    """La imagen del captcha viene dentro de la página de entrada (base64)."""

    images = _document(page).xpath("//*[@id='divCaptcha']//img")
    if not images:
        raise PortalError("El portal no mostró el captcha; intente de nuevo en un momento.")

    source = images[0].get("src", "")
    match = re.match(r"data:image/[^;]+;base64,(.*)", source, re.S)
    if not match:
        raise PortalError("El captcha del portal vino en un formato desconocido.")
    return base64.b64decode(match.group(1))


def ajax_values(body: str) -> dict[str, str]:
    """Campos ocultos que trae una respuesta parcial de ASP.NET (separada por |)."""

    tokens = body.split("|")
    values = {}
    for key in _AJAX_KEYS:
        for index, token in enumerate(tokens[:-1]):
            if token == key:
                values[key] = tokens[index + 1]
                break
    return values


def _parse_datetime(text: str) -> datetime | None:
    text = text.strip()
    for pattern in ("%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    return None


def result_rows(body: str) -> list[PortalRow]:
    """Renglones de la tabla de resultados, ubicando columnas por su título."""

    tables = _document(body).xpath("//table[@id='ctl00_MainContent_tblResult']")
    if not tables:
        return []

    rows = tables[0].xpath("./tr | ./tbody/tr")
    if len(rows) < 2:
        return []

    headers = [" ".join(cell.text_content().split()) for cell in rows[0].xpath("./th | ./td")]
    index = {key: headers.index(caption) for key, caption in CAPTIONS.items() if caption in headers}
    if "uuid" not in index:
        raise PortalError("El portal cambió la tabla de resultados (no se encontró «Folio Fiscal»).")

    found = []
    for row in rows[1:]:
        cells = row.xpath("./td")

        def value(key: str) -> str:
            position = index.get(key)
            if position is None or position >= len(cells):
                return ""
            return " ".join(cells[position].text_content().split())

        uuid = value("uuid")
        if not uuid:
            continue

        link = ""
        for span in row.xpath(".//*[@id='BtnDescarga']"):
            match = _XML_LINK.search(span.get("onclick", ""))
            if match:
                link = PORTAL + match.group(1)

        found.append(
            PortalRow(
                uuid=uuid,
                issuer_rfc=value("issuer_rfc"),
                issuer_name=value("issuer_name"),
                receiver_rfc=value("receiver_rfc"),
                receiver_name=value("receiver_name"),
                issued_at=_parse_datetime(value("issued_at")),
                total=value("total"),
                effect=value("effect"),
                status=value("status"),
                xml_url=link,
                pac=value("pac"),
                certified_at=_parse_datetime(value("certified_at")),
                cancelled_at=_parse_datetime(value("cancelled_at")),
            )
        )
    return found


# ----------------------------------------------------------------------
# Campos de búsqueda
# ----------------------------------------------------------------------


def received_fields(day: date, start: time, end: time) -> dict[str, str]:
    """Recibidos se consultan por un solo día, con hora inicial y final."""

    prefix = "ctl00$MainContent$CldFecha$"
    return {
        prefix + "DdlAnio": str(day.year),
        prefix + "DdlMes": str(day.month),
        prefix + "DdlDia": f"{day.day:02d}",
        prefix + "DdlHora": str(start.hour),
        prefix + "DdlMinuto": str(start.minute),
        prefix + "DdlSegundo": str(start.second),
        prefix + "DdlHoraFin": str(end.hour),
        prefix + "DdlMinutoFin": str(end.minute),
        prefix + "DdlSegundoFin": str(end.second),
    }


def issued_fields(start: datetime, end: datetime) -> dict[str, str]:
    first = "ctl00$MainContent$CldFechaInicial2$"
    last = "ctl00$MainContent$CldFechaFinal2$"
    return {
        "ctl00$MainContent$hfInicial": str(start.year),
        first + "Calendario_text": f"{start:%d/%m/%Y}",
        first + "DdlHora": str(start.hour),
        first + "DdlMinuto": str(start.minute),
        first + "DdlSegundo": str(start.second),
        "ctl00$MainContent$hfFinal": str(end.year),
        last + "Calendario_text": f"{end:%d/%m/%Y}",
        last + "DdlHora": str(end.hour),
        last + "DdlMinuto": str(end.minute),
        last + "DdlSegundo": str(end.second),
    }


def split_while_full(
    query: Callable[[datetime, datetime], list[PortalRow]],
    start: datetime,
    end: datetime,
) -> tuple[list[PortalRow], bool]:
    """
    Consulta [start, end] de un mismo día partiendo el rango a la mitad
    mientras el portal devuelva su máximo de 500 renglones.

    Devuelve los renglones y si quedó algún segundo con 500 o más (el
    portal ya no deja ver más ahí).
    """

    midnight = datetime.combine(start.date(), time(0, 0, 0))
    lower = int((start - midnight).total_seconds())
    upper = int((end - midnight).total_seconds())

    rows: list[PortalRow] = []
    capped = False
    first, last = lower, upper

    while True:
        found = query(midnight + timedelta(seconds=first), midnight + timedelta(seconds=last))
        if len(found) >= MAX_ROWS and last > first:
            last = first + (last - first) // 2
            continue
        if len(found) >= MAX_ROWS:
            capped = True

        rows.extend(found)
        if last >= upper:
            break
        first, last = last + 1, upper

    return rows, capped


# ----------------------------------------------------------------------
# Cliente
# ----------------------------------------------------------------------


class SatTlsAdapter(HTTPAdapter):
    """
    El servidor de entrada del SAT (cfdiau.sat.gob.mx) todavía usa una llave
    Diffie-Hellman corta que OpenSSL rechaza con su nivel de seguridad
    normal ("DH_KEY_TOO_SMALL"). Solo para los sitios del SAT se baja ese
    nivel a 1; el certificado y el nombre del servidor se siguen validando.
    """

    def _context(self) -> ssl.SSLContext:
        context = ssl.create_default_context()
        context.set_ciphers("DEFAULT:@SECLEVEL=1")
        return context

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = self._context()
        return super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, *args, **kwargs):
        kwargs["ssl_context"] = self._context()
        return super().proxy_manager_for(*args, **kwargs)


def new_session() -> requests.Session:
    session = requests.Session()
    adapter = SatTlsAdapter()
    session.mount(f"https://{LOGIN_HOST}/", adapter)
    session.mount(f"https://{PORTAL_HOST}/", adapter)
    return session


class PortalClient:
    def __init__(self, session: requests.Session | None = None) -> None:
        self.session = session or new_session()
        self.current_url = LOGIN
        self.rfc = ""
        self.logged_in = False
        self.trace: Callable[[str], None] = lambda _: None
        """Recibe cada paso (sin contraseñas) para mostrarlo en Avance."""
        self.stopped: Callable[[], bool] = lambda: False
        """¿Se pidió detener? Se revisa durante las pausas de los reintentos."""

    # -- encabezados --------------------------------------------------------

    @staticmethod
    def _headers(referer: str = "", host: str = "", ajax: bool = False, post: bool = False) -> dict:
        headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "es-MX,es;q=0.8,en-US;q=0.5",
            "User-Agent": USER_AGENT,
        }
        if referer:
            headers["Referer"] = referer
        if post:
            headers["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"
            headers["Pragma"] = "no-cache"
            if host:
                headers["Host"] = host
        if ajax:
            headers["X-MicrosoftAjax"] = "Delta=true"
            headers["X-Requested-With"] = "XMLHttpRequest"
        return headers

    def _step(self, method: str, url: str, response) -> None:
        where = urlsplit(getattr(response, "url", "") or url)
        size = len(getattr(response, "content", b"") or b"")
        self.trace(
            f"  {method} {urlsplit(url).netloc}{urlsplit(url).path} → "
            f"{getattr(response, 'status_code', 200)} {where.netloc}{where.path} ({size // 1024} KB)"
        )

    def _pause(self, seconds: float) -> None:
        until = clock.monotonic() + seconds
        while True:
            if self.stopped():
                raise PortalStopped("Detenido.")
            left = until - clock.monotonic()
            if left <= 0:
                return
            clock.sleep(min(left, 0.5))

    def _send(self, send: Callable, url: str, retry: bool = True, **options):
        """
        Envía y reintenta con pausas si el SAT corta la conexión, no contesta
        o responde con un error suyo (5xx). Los demás errores no se reintentan.
        """

        pauses = RETRY_PAUSES if retry else ()
        for attempt in range(len(pauses) + 1):
            try:
                response = send(url, timeout=TIMEOUT, **options)
                status = getattr(response, "status_code", 200)
                if status < 500:
                    response.raise_for_status()
                    return response
                reason = f"error {status} del SAT"
            except (
                requests.ConnectionError,
                requests.Timeout,
                requests.exceptions.ChunkedEncodingError,
            ) as error:
                reason = "tardó demasiado" if isinstance(error, requests.Timeout) else "cortó la conexión"

            if attempt < len(pauses):
                self.trace(
                    f"El portal del SAT no responde ({reason}). "
                    f"Reintento {attempt + 1} de {len(pauses)} en {pauses[attempt]} segundos…"
                )
                self._pause(pauses[attempt])

        tried = f" después de {len(pauses) + 1} intentos" if pauses else ""
        raise PortalUnavailable(
            f"El portal del SAT no responde{tried} ({reason}). Intente más tarde."
        )

    def _get(self, url: str, retry: bool = True, **headers) -> str:
        response = self._send(self.session.get, url, retry, headers=self._headers(**headers))
        self._step("GET", url, response)
        self.current_url = getattr(response, "url", "") or url
        return response.text

    def _post(self, url: str, data: dict, retry: bool = True, **headers) -> str:
        response = self._send(
            self.session.post, url, retry, data=data, headers=self._headers(post=True, **headers)
        )
        self._step("POST", url, response)
        self.current_url = getattr(response, "url", "") or url
        return response.text

    # -- entrar y salir -----------------------------------------------------

    def captcha(self) -> bytes:
        """Abre la página de entrada y devuelve la imagen del captcha."""

        self.session.cookies.clear()
        self.logged_in = False
        return captcha_image(self._get(LOGIN))

    def login(self, rfc: str, ciec: str, captcha: str) -> None:
        """Entra al portal. Antes hay que llamar captcha() en la misma sesión."""

        rfc = rfc.strip().upper()
        body = self._post(
            LOGIN,
            {
                "Ecom_User_ID": rfc,
                "Ecom_Password": ciec,
                "option": "credential",
                "submit": "Enviar",
                "userCaptcha": captcha.strip(),
            },
            # La CIEC se manda una sola vez: el captcha ya se usó y varios
            # intentos seguidos podrían bloquear la contraseña.
            retry=False,
            referer=LOGIN,
            host=LOGIN_HOST,
        )
        if "Ecom_User_ID" in body:
            raise PortalLoginError(
                "El SAT no aceptó la entrada: revise la contraseña CIEC y el captcha "
                "(el captcha distingue mayúsculas y cambia en cada intento)."
            )

        self._enter_portal(rfc, body)
        self.rfc = rfc
        self.logged_in = True

    def _enter_portal(self, rfc: str, page: str) -> None:
        marker = f"RFC Autenticado: {rfc}"

        # Después de la entrada el SAT encadena páginas con un formulario que
        # el navegador envía solo; cada uno se manda a la dirección que indica.
        opened_portal = False
        for _ in range(8):
            if marker in page:
                return
            forms = _document(page).xpath("//form")
            values = form_inputs(page)
            if forms and values:
                action = forms[0].get("action") or self.current_url
                page = self._post(urljoin(self.current_url, action), values)
            elif not opened_portal:
                opened_portal = True
                page = self._get(PORTAL)
            else:
                break

        if marker not in page:
            raise PortalLoginError(
                "No se pudo abrir el portal con ese RFC; vea los pasos en Avance e intente de nuevo."
            )

    def logout(self) -> None:
        if self.logged_in:
            try:
                self._get(LOGOUT, retry=False, referer=PORTAL)
            except (PortalError, requests.RequestException):
                pass
        self.session.cookies.clear()
        self.logged_in = False

    # -- consultas ----------------------------------------------------------

    def _search(self, url: str, fields: dict[str, str]) -> list[PortalRow]:
        page = self._get(url)
        if "Ecom_User_ID" in page or "ctl00$MainContent" not in page:
            self.logged_in = False
            raise PortalSessionExpired("La sesión del portal terminó; vuelva a entrar con el captcha.")

        base = form_inputs(page, (r"^ctl00\$MainContent\$Btn.+", r"^seleccionador$"))
        ajax = {
            "__ASYNCPOST": "true",
            "__EVENTARGUMENT": "",
            "__EVENTTARGET": "ctl00$MainContent$RdoFechas",
            "__LASTFOCUS": "",
            "ctl00$MainContent$FiltroCentral": "RdoFechas",
            "ctl00$ScriptManager1": "ctl00$MainContent$UpnlBusqueda|ctl00$MainContent$RdoFechas",
        }

        partial = self._post(url, {**base, **ajax}, referer=url, host=PORTAL_HOST, ajax=True)
        search = {
            **base,
            **ajax,
            **ajax_values(partial),
            "ctl00$MainContent$BtnBusqueda": "Buscar CFDI",
            "ctl00$MainContent$ddlComplementos": "-1",
            "ctl00$MainContent$DdlEstadoComprobante": "-1",
            "ctl00$MainContent$TxtRfcReceptor": "",
            "ctl00$MainContent$TxtRfcTercero": "",
            **fields,
        }
        body = self._post(url, search, referer=url, host=PORTAL_HOST, ajax=True)
        return result_rows(body)

    def search_day(
        self, direction: DownloadDirection, start: datetime, end: datetime
    ) -> tuple[list[PortalRow], bool]:
        """Consulta un día (de start a end, mismo día) partiendo si hay 500 o más."""

        if start.date() != end.date():
            raise ValueError("Cada consulta al portal es de un solo día.")

        if direction is DownloadDirection.RECEIVED:
            def query(a: datetime, b: datetime) -> list[PortalRow]:
                return self._search(CONSULTA_RECEPTOR, received_fields(a.date(), a.time(), b.time()))
        else:
            def query(a: datetime, b: datetime) -> list[PortalRow]:
                return self._search(CONSULTA_EMISOR, issued_fields(a, b))

        return split_while_full(query, start, end)

    def download_xml(self, url: str) -> bytes:
        response = self._send(self.session.get, url, headers=self._headers(referer=PORTAL))
        content = response.content
        if b'UUID="' not in content and b"UUID='" not in content:
            if b"Ecom_User_ID" in content:
                self.logged_in = False
                raise PortalSessionExpired("La sesión del portal terminó; vuelva a entrar con el captcha.")
            raise PortalError("El portal no entregó un XML.")
        return content
