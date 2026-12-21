"""CRE del SEE del contribuyente. Firma local y transporte exclusivo de pruebas."""

from __future__ import annotations

import base64
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import etree as xml
from signxml import XMLSigner, XMLVerifier, methods

from invoicebot.domain.ruc import validate_ruc
from invoicebot.errors import UserError
from invoicebot.money import format_cents

UBL = "urn:oasis:names:specification:ubl:schema:xsd:"
SUNAT = "urn:sunat:names:specification:ubl:peru:schema:xsd:"
NS = {
    "cbc": UBL + "CommonBasicComponents-2",
    "cac": UBL + "CommonAggregateComponents-2",
    "ext": UBL + "CommonExtensionComponents-2",
    "sac": SUNAT + "SunatAggregateComponents-1",
    "ds": "http://www.w3.org/2000/09/xmldsig#",
}
SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
SEC = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
BETA = "https://e-beta.sunat.gob.pe/ol-ti-itemision-otroscpe-gem-beta/billService"


@dataclass(frozen=True)
class Retention:
    agent: str
    agent_name: str
    supplier: str
    supplier_name: str
    invoice: str
    issued: date
    paid: date
    gross: int
    retained: int


def demo() -> Retention:
    return Retention(
        "20601234565",
        "AGENTE DE PRUEBA",
        "20100047218",
        "PROVEEDOR DE PRUEBA",
        "F001-777",
        date.today(),
        date.today(),
        118000,
        3540,
    )


def demo_certificate() -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name(
        [x509.NameAttribute(x509.NameOID.COMMON_NAME, "InvoiceBot PRUEBA SIN VALOR FISCAL")]
    )
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .sign(key, hashes.SHA256())
    )
    return key, cert


def load_certificate(path: Path, password: str) -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
    try:
        key, cert, _ = pkcs12.load_key_and_certificates(path.read_bytes(), password.encode())
    except (ValueError, OSError):
        raise UserError("No se pudo abrir el certificado PKCS#12") from None
    if (
        not isinstance(key, rsa.RSAPrivateKey)
        or not cert
        or not (cert.not_valid_before_utc <= datetime.now(UTC) <= cert.not_valid_after_utc)
    ):
        raise UserError("Se necesita un certificado RSA vigente con su clave privada")
    return key, cert


def signed_zip(
    item: Retention, identifier: str, key: rsa.RSAPrivateKey, cert: x509.Certificate
) -> tuple[str, bytes]:
    if not re.fullmatch(r"R[A-Z0-9]{3}-[1-9][0-9]{0,7}", identifier):
        raise UserError("Usa una serie y correlativo como R001-1")
    if (
        not validate_ruc(item.agent).valid
        or not validate_ruc(item.supplier).valid
        or item.agent == item.supplier
        or not re.fullmatch("[A-Z0-9]{1,4}-[0-9]{1,8}", item.invoice)
        or not 0 < item.retained < item.gross < 10**14
        or item.paid < item.issued
        or any(
            not name.strip() or len(name) > 100 for name in (item.agent_name, item.supplier_name)
        )
    ):
        raise UserError("Datos de la retención inválidos o incompletos")

    def add(parent: Any, tag: str, value: str | None = None, **attrs: str) -> Any:
        prefix, local = tag.split(":")
        child = xml.SubElement(parent, xml.QName(NS[prefix], local), **attrs)
        child.text = value
        return child

    def party(parent: Any, ruc: str, name: str) -> None:
        add(add(parent, "cac:PartyIdentification"), "cbc:ID", ruc, schemeID="6")
        add(add(parent, "cac:PartyLegalEntity"), "cbc:RegistrationName", name)

    def amount(parent: Any, tag: str, value: int) -> None:
        add(parent, tag, format_cents(value), currencyID="PEN")

    nsmap: dict[str | None, str] = {None: SUNAT + "Retention-1"}
    for prefix, uri in NS.items():
        nsmap[prefix] = uri
    root = xml.Element("{" + SUNAT + "Retention-1}Retention", nsmap=nsmap)
    ext = add(add(add(root, "ext:UBLExtensions"), "ext:UBLExtension"), "ext:ExtensionContent")
    add(ext, "ds:Signature", Id="placeholder")
    add(root, "cbc:UBLVersionID", "2.0")
    add(root, "cbc:CustomizationID", "1.0")
    signature = add(root, "cac:Signature")
    add(signature, "cbc:ID", "IDSign")
    signer = add(signature, "cac:SignatoryParty")
    add(add(signer, "cac:PartyIdentification"), "cbc:ID", item.agent)
    add(add(signer, "cac:PartyName"), "cbc:Name", item.agent_name)
    attachment = add(signature, "cac:DigitalSignatureAttachment")
    add(add(attachment, "cac:ExternalReference"), "cbc:URI", "#SignatureCRE")
    add(root, "cbc:ID", identifier)
    add(root, "cbc:IssueDate", item.paid.isoformat())
    party(add(root, "cac:AgentParty"), item.agent, item.agent_name)
    party(add(root, "cac:ReceiverParty"), item.supplier, item.supplier_name)
    add(root, "sac:SUNATRetentionSystemCode", "01")
    add(root, "sac:SUNATRetentionPercent", "3")
    net = item.gross - item.retained
    amount(root, "cbc:TotalInvoiceAmount", item.retained)
    amount(root, "sac:SUNATTotalPaid", net)
    reference = add(root, "sac:SUNATRetentionDocumentReference")
    add(reference, "cbc:ID", item.invoice, schemeID="01")
    add(reference, "cbc:IssueDate", item.issued.isoformat())
    amount(reference, "cbc:TotalInvoiceAmount", item.gross)
    payment = add(reference, "cac:Payment")
    add(payment, "cbc:ID", "1")
    amount(payment, "cbc:PaidAmount", item.gross)
    add(payment, "cbc:PaidDate", item.paid.isoformat())
    info = add(reference, "sac:SUNATRetentionInformation")
    amount(info, "sac:SUNATRetentionAmount", item.retained)
    add(info, "sac:SUNATRetentionDate", item.paid.isoformat())
    amount(info, "sac:SUNATNetTotalPaid", net)
    signed = XMLSigner(
        method=methods.enveloped, c14n_algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
    ).sign(root, key=key, cert=[cert], exclude_c14n_transform_element=True)
    signed.find(".//ds:Signature", NS).set("Id", "SignatureCRE")
    content = xml.tostring(signed, encoding="UTF-8", xml_declaration=True)
    XMLVerifier().verify(content, x509_cert=cert)
    stem = f"{item.agent}-20-{identifier}"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(stem + ".xml", content)
    return stem + ".zip", output.getvalue()


def _parse(data: bytes) -> Any:
    return xml.fromstring(
        data, parser=xml.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    )


def send_demo(
    identifier: str, *, transport: httpx.BaseTransport | None = None
) -> tuple[str, bytes, bytes]:
    """El único mensaje que puede salir es la muestra fija con certificado efímero."""
    item = demo()
    filename, data = signed_zip(item, identifier, *demo_certificate())
    envelope = xml.Element(
        xml.QName(SOAP, "Envelope"),
        nsmap={"soapenv": SOAP, "wsse": SEC, "ser": "http://service.sunat.gob.pe"},
    )
    header = xml.SubElement(envelope, xml.QName(SOAP, "Header"))
    security = xml.SubElement(header, xml.QName(SEC, "Security"))
    token = xml.SubElement(security, xml.QName(SEC, "UsernameToken"))
    xml.SubElement(token, xml.QName(SEC, "Username")).text = item.agent + "MODDATOS"
    xml.SubElement(token, xml.QName(SEC, "Password")).text = "moddatos"
    body = xml.SubElement(envelope, xml.QName(SOAP, "Body"))
    bill = xml.SubElement(body, "{http://service.sunat.gob.pe}sendBill")
    xml.SubElement(bill, "fileName").text = filename
    xml.SubElement(bill, "contentFile").text = base64.b64encode(data).decode()
    try:
        with httpx.Client(transport=transport, timeout=45, follow_redirects=False) as client:
            response = client.post(
                BETA,
                content=xml.tostring(envelope),
                headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": "sendBill"},
            )
            response.raise_for_status()
        payload = _parse(response.content).findtext(".//{*}applicationResponse")
        if not payload or len(payload) > 4_000_000:
            raise UserError("SEE beta no devolvió una constancia")
        receipt = base64.b64decode("".join(payload.split()), validate=True)
        with zipfile.ZipFile(io.BytesIO(receipt)) as archive:
            files = [entry for entry in archive.infolist() if not entry.is_dir()]
            expected = "R-" + filename[:-4] + ".xml"
            if (
                len(files) != 1
                or files[0].filename.lower() != expected.lower()
                or files[0].file_size > 2_000_000
            ):
                raise UserError("Constancia beta inesperada")
            doc = _parse(archive.read(files[0]))
        response_node = doc.find(".//cac:DocumentResponse/cac:Response", NS)
        if (
            response_node is None
            or response_node.findtext("cbc:ReferenceID", namespaces=NS) != identifier
            or response_node.findtext("cbc:ResponseCode", namespaces=NS) != "0"
        ):
            raise UserError("Constancia beta rechazada o sin referencia al comprobante")
        return filename, data, receipt
    except (httpx.HTTPError, xml.XMLSyntaxError, zipfile.BadZipFile, ValueError):
        raise UserError("No se pudo validar la respuesta del SEE beta") from None
