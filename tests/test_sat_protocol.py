"""
===============================================================================
SAT Downloader Pro
Archivo    : tests/test_sat_protocol.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Pruebas del protocolo del web service de descarga masiva (v1.5) con una
    e.firma de prueba generada en memoria (no es una e.firma real).
===============================================================================
"""

from __future__ import annotations

import base64
import copy
import hashlib
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree

from models.enums import (
    DocumentStatus,
    DocumentType,
    DownloadDirection,
    DownloadStatus,
    RequestType,
)
from sat import endpoints
from sat.authentication_response import AuthenticationResponseParser
from sat.download_client import DownloadClient
from sat.download_response import DownloadResponseParser
from sat.fiel import Fiel, FielError
from sat.request_client import RequestClient
from sat.request_manager import DownloadParameters, FolioParameters
from sat.request_response import RequestResponseParser
from sat.sat_client import SatClient
from sat.soap_client import SatServiceError, SoapClient
from sat.soap_signer import SoapSigner, canonicalize
from sat.verify_client import VerifyClient
from sat.verify_response import VerifyResponseParser

RFC = "AAA010101AAA"
PASSWORD = "12345678a"
CERT_NUMBER = "30001000000500003416"

NS = {
    "s": "http://schemas.xmlsoap.org/soap/envelope/",
    "u": (
        "http://docs.oasis-open.org/wss/2004/01/"
        "oasis-200401-wss-wssecurity-utility-1.0.xsd"
    ),
    "o": (
        "http://docs.oasis-open.org/wss/2004/01/"
        "oasis-200401-wss-wssecurity-secext-1.0.xsd"
    ),
    "ds": "http://www.w3.org/2000/09/xmldsig#",
    "des": "http://DescargaMasivaTerceros.sat.gob.mx",
}


def make_test_fiel_files(
    rfc: str = RFC,
    password: str = PASSWORD,
    days_valid: int = 365,
) -> tuple[bytes, bytes]:
    """Genera un .cer y un .key (PKCS#8 cifrado, DER) como los del SAT."""

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, "EMPRESA DE PRUEBA"),
            x509.NameAttribute(
                x509.ObjectIdentifier("2.5.4.45"),
                f"{rfc} / XAXX010101000",
            ),
        ]
    )
    issuer = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "AC DE PRUEBA")]
    )
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(int.from_bytes(CERT_NUMBER.encode("ascii"), "big"))
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=days_valid))
        .sign(key, hashes.SHA256())
    )

    certificate_der = certificate.public_bytes(serialization.Encoding.DER)
    key_der = key.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password.encode("utf-8")),
    )

    return certificate_der, key_der


_CER, _KEY = make_test_fiel_files()


def make_fiel() -> Fiel:
    return Fiel.from_bytes(_CER, _KEY, PASSWORD)


def sha1_b64(data: bytes) -> str:
    return base64.b64encode(hashlib.sha1(data).digest()).decode("ascii")


class SignatureAssertions(unittest.TestCase):
    """Comprobaciones comunes de una firma XML-DSig."""

    def assert_signature_valid(
        self,
        fiel: Fiel,
        signature: etree._Element,
        digested: bytes,
    ) -> None:
        digest = signature.findtext(".//ds:DigestValue", namespaces=NS)
        self.assertEqual(digest, sha1_b64(digested))

        signed_info = signature.find("ds:SignedInfo", NS)
        value = signature.findtext("ds:SignatureValue", namespaces=NS)
        self.assertTrue(fiel.verify_sha1(value, canonicalize(signed_info)))


class TestFiel(unittest.TestCase):
    def test_loads_certificate_data(self) -> None:
        fiel = make_fiel()

        self.assertEqual(fiel.rfc, RFC)
        self.assertEqual(fiel.serial_number(), CERT_NUMBER)
        self.assertEqual(fiel.name, "EMPRESA DE PRUEBA")
        self.assertTrue(fiel.is_current())

    def test_wrong_password(self) -> None:
        with self.assertRaises(FielError):
            Fiel.from_bytes(_CER, _KEY, "otra")

    def test_empty_password(self) -> None:
        with self.assertRaises(FielError):
            Fiel.from_bytes(_CER, _KEY, "")

    def test_key_must_match_certificate(self) -> None:
        other_cer, _ = make_test_fiel_files()

        with self.assertRaises(FielError):
            Fiel.from_bytes(other_cer, _KEY, PASSWORD)

    def test_expired_fiel_is_rejected_by_client(self) -> None:
        fiel = make_fiel()

        with mock.patch.object(Fiel, "is_current", return_value=False):
            with self.assertRaises(FielError):
                SatClient().configure(fiel)


class TestAuthenticationEnvelope(SignatureAssertions):
    def test_signed_timestamp(self) -> None:
        fiel = make_fiel()
        created = datetime(2026, 12, 14, 18, 0, 0, tzinfo=timezone.utc)

        xml = SoapSigner(fiel).authentication(
            created=created,
            token_id="uuid-test-1",
        )
        root = etree.fromstring(xml.encode("utf-8"))

        timestamp = root.find(".//u:Timestamp", NS)
        self.assertEqual(timestamp.get(f"{{{NS['u']}}}Id"), "_0")
        self.assertEqual(
            timestamp.findtext("u:Created", namespaces=NS),
            "2026-12-14T18:00:00.000Z",
        )
        self.assertEqual(
            timestamp.findtext("u:Expires", namespaces=NS),
            "2026-12-14T18:05:00.000Z",
        )

        self.assertEqual(
            canonicalize(timestamp).decode("utf-8"),
            f'<u:Timestamp xmlns:u="{NS["u"]}" u:Id="_0">'
            "<u:Created>2026-12-14T18:00:00.000Z</u:Created>"
            "<u:Expires>2026-12-14T18:05:00.000Z</u:Expires>"
            "</u:Timestamp>",
        )

        signature = root.find(".//ds:Signature", NS)
        self.assertEqual(
            signature.find(".//ds:Reference", NS).get("URI"),
            "#_0",
        )
        self.assert_signature_valid(fiel, signature, canonicalize(timestamp))

        token = root.find(".//o:BinarySecurityToken", NS)
        self.assertEqual(token.text, fiel.certificate_base64())
        self.assertEqual(
            root.find(".//o:Reference", NS).get("URI"),
            "#uuid-test-1",
        )

        body = root.find("s:Body", NS)
        self.assertEqual(
            body[0].tag,
            "{http://DescargaMasivaTerceros.gob.mx}Autentica",
        )


class TestRequestEnvelopes(SignatureAssertions):
    def setUp(self) -> None:
        self.fiel = make_fiel()
        self.client = RequestClient(self.fiel)

    def _solicitud(self, xml: str):
        root = etree.fromstring(xml.encode("utf-8"))
        operation = root.find("s:Body", NS)[0]
        solicitud = operation[0]
        return root, operation, solicitud

    def _assert_enveloped_signature(self, operation, solicitud) -> None:
        unsigned = copy.deepcopy(operation)
        node = unsigned[0]
        node.remove(node.find("ds:Signature", NS))

        signature = solicitud.find("ds:Signature", NS)
        self.assertEqual(
            signature.find(".//ds:Reference", NS).get("URI"),
            "",
        )
        self.assert_signature_valid(self.fiel, signature, canonicalize(unsigned))

        self.assertEqual(
            signature.findtext(".//ds:X509SerialNumber", namespaces=NS),
            CERT_NUMBER,
        )
        self.assertEqual(
            signature.findtext(".//ds:X509Certificate", namespaces=NS),
            self.fiel.certificate_base64(),
        )

    def test_issued(self) -> None:
        parameters = DownloadParameters(
            rfc=RFC.lower(),
            start=datetime(2026, 11, 1),
            end=datetime(2026, 11, 30, 23, 59, 59),
            direction=DownloadDirection.ISSUED,
            document_type=DocumentType.INGRESO,
            counterparts=["XAXX010101000"],
        )

        from sat.request_manager import RequestManager

        xml = self.client.build_request(RequestManager().create_request(parameters))
        _, operation, solicitud = self._solicitud(xml)

        self.assertEqual(
            operation.tag,
            f"{{{NS['des']}}}SolicitaDescargaEmitidos",
        )
        self.assertEqual(
            dict(solicitud.attrib),
            {
                "EstadoComprobante": "Todos",
                "FechaFinal": "2026-11-30T23:59:59",
                "FechaInicial": "2026-11-01T00:00:00",
                "RfcEmisor": RFC,
                "RfcSolicitante": RFC,
                "TipoComprobante": "I",
                "TipoSolicitud": "CFDI",
            },
        )
        self.assertEqual(
            [e.text for e in solicitud.iterfind("des:RfcReceptores/des:RfcReceptor", NS)],
            ["XAXX010101000"],
        )
        self.assertEqual(
            self.client.soap_action(),
            "http://DescargaMasivaTerceros.sat.gob.mx/"
            "ISolicitaDescargaService/SolicitaDescargaEmitidos",
        )
        self._assert_enveloped_signature(operation, solicitud)

    def test_received_xml_forces_active(self) -> None:
        from sat.request_manager import RequestManager

        parameters = RequestManager().create_request(
            DownloadParameters(
                rfc=RFC,
                start=datetime(2026, 11, 1),
                end=datetime(2026, 11, 2),
                direction=DownloadDirection.RECEIVED,
                counterparts=["XAXX010101000"],
            )
        )
        _, operation, solicitud = self._solicitud(self.client.build_request(parameters))

        self.assertEqual(operation.tag, f"{{{NS['des']}}}SolicitaDescargaRecibidos")
        self.assertEqual(solicitud.get("RfcReceptor"), RFC)
        self.assertEqual(solicitud.get("RfcEmisor"), "XAXX010101000")
        self.assertEqual(solicitud.get("EstadoComprobante"), "Vigente")
        self.assertIsNone(solicitud.find("des:RfcReceptores", NS))
        self._assert_enveloped_signature(operation, solicitud)

    def test_received_metadata_keeps_all(self) -> None:
        from sat.request_manager import RequestManager

        parameters = RequestManager().create_request(
            DownloadParameters(
                rfc=RFC,
                start=datetime(2026, 11, 1),
                end=datetime(2026, 11, 2),
                direction=DownloadDirection.RECEIVED,
                request_type=RequestType.METADATA,
            )
        )
        _, _, solicitud = self._solicitud(self.client.build_request(parameters))

        self.assertEqual(solicitud.get("TipoSolicitud"), "Metadata")
        self.assertEqual(solicitud.get("EstadoComprobante"), "Todos")

    def test_received_xml_cancelled_rejected(self) -> None:
        from sat.request_manager import RequestManager

        with self.assertRaises(ValueError):
            RequestManager().create_request(
                DownloadParameters(
                    rfc=RFC,
                    start=datetime(2026, 11, 1),
                    end=datetime(2026, 11, 2),
                    direction=DownloadDirection.RECEIVED,
                    document_status=DocumentStatus.CANCELLED,
                )
            )

    def test_invalid_parameters(self) -> None:
        from sat.request_manager import RequestManager

        manager = RequestManager()

        with self.assertRaises(ValueError):
            manager.create_request(
                DownloadParameters(
                    rfc="NO-ES-RFC",
                    start=datetime(2026, 11, 1),
                    end=datetime(2026, 11, 2),
                    direction=DownloadDirection.ISSUED,
                )
            )

        with self.assertRaises(ValueError):
            manager.create_request(
                DownloadParameters(
                    rfc=RFC,
                    start=datetime(2026, 11, 2),
                    end=datetime(2026, 11, 1),
                    direction=DownloadDirection.ISSUED,
                )
            )

    def test_folio(self) -> None:
        from sat.request_manager import RequestManager

        parameters = RequestManager().validate_folio(
            FolioParameters(rfc=RFC, uuid="a2f1c2d3-1234-4abc-9def-0123456789ab")
        )
        _, operation, solicitud = self._solicitud(self.client.build_request(parameters))

        self.assertEqual(operation.tag, f"{{{NS['des']}}}SolicitaDescargaFolio")
        self.assertEqual(
            {k: v for k, v in solicitud.attrib.items()},
            {
                "Folio": "A2F1C2D3-1234-4ABC-9DEF-0123456789AB",
                "RfcSolicitante": RFC,
            },
        )
        self._assert_enveloped_signature(operation, solicitud)

    def test_verify_digest_matches_reference_format(self) -> None:
        xml = VerifyClient(self.fiel).build_request("REQ-1")
        _, operation, solicitud = self._solicitud(xml)

        unsigned = copy.deepcopy(operation)
        unsigned[0].remove(unsigned[0].find("ds:Signature", NS))

        self.assertEqual(
            canonicalize(unsigned).decode("utf-8"),
            '<des:VerificaSolicitudDescarga xmlns:des="'
            'http://DescargaMasivaTerceros.sat.gob.mx">'
            f'<des:solicitud IdSolicitud="REQ-1" RfcSolicitante="{RFC}">'
            "</des:solicitud></des:VerificaSolicitudDescarga>",
        )
        self._assert_enveloped_signature(operation, solicitud)

    def test_download_envelope(self) -> None:
        client = DownloadClient(self.fiel)
        _, operation, solicitud = self._solicitud(client.build_request("PKG_01"))

        self.assertEqual(
            operation.tag,
            f"{{{NS['des']}}}PeticionDescargaMasivaTercerosEntrada",
        )
        self.assertEqual(solicitud.tag, f"{{{NS['des']}}}peticionDescarga")
        self.assertEqual(solicitud.get("IdPaquete"), "PKG_01")
        self.assertEqual(solicitud.get("RfcSolicitante"), RFC)
        self.assertEqual(
            client.endpoint(),
            "https://cfdidescargamasiva.clouda.sat.gob.mx/DescargaMasivaService.svc",
        )
        self.assertEqual(
            client.build_headers("TOKEN")["SOAPAction"],
            "http://DescargaMasivaTerceros.sat.gob.mx/"
            "IDescargaMasivaTercerosService/Descargar",
        )
        self._assert_enveloped_signature(operation, solicitud)

    def test_requires_fiel(self) -> None:
        with self.assertRaises(RuntimeError):
            VerifyClient().build_request("REQ-1")


class TestSatResponses(unittest.TestCase):
    """Respuestas con el formato real del SAT (datos en atributos)."""

    def test_authentication(self) -> None:
        xml = (
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:u="' + NS["u"] + '"><s:Header><o:Security '
            'xmlns:o="' + NS["o"] + '"><u:Timestamp u:Id="_0">'
            "<u:Created>2026-12-14T18:00:00.000Z</u:Created>"
            "<u:Expires>2026-12-14T18:05:00.000Z</u:Expires>"
            "</u:Timestamp></o:Security></s:Header><s:Body>"
            '<AutenticaResponse xmlns="http://DescargaMasivaTerceros.gob.mx">'
            "<AutenticaResult>eyJ0b2tlbiI6IjEyMyJ9</AutenticaResult>"
            "</AutenticaResponse></s:Body></s:Envelope>"
        )

        result = AuthenticationResponseParser().parse(xml)

        self.assertTrue(result.success)
        self.assertEqual(result.token, "eyJ0b2tlbiI6IjEyMyJ9")
        self.assertEqual(
            result.expires_at,
            datetime(2026, 12, 14, 18, 5, tzinfo=timezone.utc),
        )

    def test_authentication_fault(self) -> None:
        xml = (
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            "<s:Body><s:Fault><faultcode>a:InvalidSecurity</faultcode>"
            "<faultstring>An error occurred when verifying security</faultstring>"
            "</s:Fault></s:Body></s:Envelope>"
        )

        result = AuthenticationResponseParser().parse(xml)

        self.assertFalse(result.success)
        self.assertIn("verifying security", result.message)

    def test_request_accepted(self) -> None:
        xml = (
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            '<s:Body><SolicitaDescargaRecibidosResponse '
            'xmlns="http://DescargaMasivaTerceros.sat.gob.mx">'
            '<SolicitaDescargaRecibidosResult IdSolicitud="4e80345d-917f" '
            f'RfcSolicitante="{RFC}" CodEstatus="5000" Mensaje="Solicitud Aceptada"/>'
            "</SolicitaDescargaRecibidosResponse></s:Body></s:Envelope>"
        )

        result = RequestResponseParser().parse(xml)

        self.assertTrue(result.success)
        self.assertEqual(result.request_id, "4e80345d-917f")
        self.assertEqual(result.message, "Solicitud Aceptada")

    def test_request_rejected(self) -> None:
        xml = (
            "<s:Envelope xmlns:s='http://schemas.xmlsoap.org/soap/envelope/'>"
            "<s:Body><SolicitaDescargaEmitidosResponse "
            "xmlns='http://DescargaMasivaTerceros.sat.gob.mx'>"
            "<SolicitaDescargaEmitidosResult CodEstatus='305' "
            "Mensaje='Certificado Inválido'/></SolicitaDescargaEmitidosResponse>"
            "</s:Body></s:Envelope>"
        )

        result = RequestResponseParser().parse(xml)

        self.assertFalse(result.success)
        self.assertEqual(result.status_code, "305")
        self.assertEqual(result.message, "Certificado Inválido")

    def _verify_xml(self, state: str, code: str = "5000", packages=()) -> str:
        ids = "".join(f"<IdsPaquetes>{p}</IdsPaquetes>" for p in packages)
        return (
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            '<s:Body><VerificaSolicitudDescargaResponse '
            'xmlns="http://DescargaMasivaTerceros.sat.gob.mx">'
            '<VerificaSolicitudDescargaResult CodEstatus="5000" '
            f'EstadoSolicitud="{state}" CodigoEstadoSolicitud="{code}" '
            f'NumeroCFDIs="{len(packages) * 10}" Mensaje="Solicitud Aceptada">'
            f"{ids}</VerificaSolicitudDescargaResult>"
            "</VerificaSolicitudDescargaResponse></s:Body></s:Envelope>"
        )

    def test_verify_states(self) -> None:
        parser = VerifyResponseParser()

        finished = parser.parse(self._verify_xml("3", packages=("P_01", "P_02")))
        self.assertTrue(finished.is_finished)
        self.assertEqual(finished.packages, ("P_01", "P_02"))
        self.assertEqual(finished.number_of_cfdis, 20)

        in_progress = parser.parse(self._verify_xml("2"))
        self.assertTrue(in_progress.is_in_progress)
        self.assertFalse(in_progress.is_finished)

        rejected = parser.parse(self._verify_xml("5", "5004"))
        self.assertTrue(rejected.is_failed)
        self.assertIn("No se encontró", rejected.status_text)

    def test_download(self) -> None:
        content = base64.b64encode(b"PK\x03\x04zip").decode("ascii")
        xml = (
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            '<s:Header><h:respuesta CodEstatus="5000" Mensaje="Solicitud Aceptada" '
            'xmlns:h="http://DescargaMasivaTerceros.sat.gob.mx"/></s:Header>'
            '<s:Body><RespuestaDescargaMasivaTercerosSalida '
            'xmlns="http://DescargaMasivaTerceros.sat.gob.mx">'
            f"<Paquete>{content}</Paquete>"
            "</RespuestaDescargaMasivaTercerosSalida></s:Body></s:Envelope>"
        )

        result = DownloadResponseParser().parse(xml, "P_01")

        self.assertTrue(result.success)
        self.assertEqual(result.content, b"PK\x03\x04zip")

    def test_entities_are_not_resolved(self) -> None:
        xml = (
            '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///c:/windows/win.ini">]>'
            '<r CodEstatus="5000" IdSolicitud="&x;"/>'
        )

        result = RequestResponseParser().parse(xml)

        self.assertNotIn("fonts", result.request_id.lower())


class TestSoapClient(unittest.TestCase):
    def test_fault_raises_with_message(self) -> None:
        response = mock.Mock(
            status_code=500,
            reason="Internal Server Error",
            text=(
                '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
                "<s:Body><s:Fault><faultstring>Token invalido</faultstring>"
                "</s:Fault></s:Body></s:Envelope>"
            ),
        )

        with mock.patch("sat.soap_client.requests.post", return_value=response):
            with self.assertRaises(SatServiceError) as context:
                SoapClient().post("https://example.invalid", "<x/>")

        self.assertIn("Token invalido", str(context.exception))
        self.assertEqual(context.exception.status_code, 500)


class TestSatClientVerifyStates(unittest.TestCase):
    """Solo una solicitud terminada pasa a lista; las fallidas pasan a error."""

    def _client(self, state: str, code: str = "5000"):
        xml = TestSatResponses()._verify_xml(state, code)

        class FakeVerify:
            def send_request(self, request_id, token):
                return xml

            def parse_response(self, response):
                return VerifyResponseParser().parse(response)

        class FakeState:
            def __init__(self):
                self.transitions = []

            def transition(self, request_id, status):
                self.transitions.append(status)

        client = SatClient()
        client.set_authentication_token("TOKEN")
        client.verify = FakeVerify()
        client.state = FakeState()
        return client

    def test_in_progress_keeps_state(self) -> None:
        client = self._client("2")
        result = client.verify_request("REQ-1")

        self.assertTrue(result.is_in_progress)
        self.assertEqual(client.state.transitions, [])

    def test_rejected_marks_error(self) -> None:
        client = self._client("5", "5004")
        client.verify_request("REQ-1")

        self.assertEqual(client.state.transitions, [DownloadStatus.ERROR])

    def test_authenticate_stores_token(self) -> None:
        client = SatClient()
        fiel = make_fiel()
        response = (
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            '<s:Body><AutenticaResponse xmlns="http://DescargaMasivaTerceros.gob.mx">'
            "<AutenticaResult>TOKEN-SAT</AutenticaResult>"
            "</AutenticaResponse></s:Body></s:Envelope>"
        )

        with mock.patch.object(SoapClient, "post", return_value=response) as post:
            result = client.authenticate(fiel)

        self.assertTrue(result.success)
        self.assertTrue(client.is_authenticated())
        self.assertEqual(client.tokens.get_token().value, "TOKEN-SAT")

        kwargs = post.call_args.kwargs
        self.assertEqual(kwargs["url"], endpoints.AUTH_URL)
        self.assertEqual(kwargs["headers"]["SOAPAction"], endpoints.AUTH_ACTION)
        self.assertIn("BinarySecurityToken", kwargs["envelope"])


if __name__ == "__main__":
    unittest.main()
