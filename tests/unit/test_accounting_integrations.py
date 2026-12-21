"""Pruebas de contratos sin conexión y sin certificados o credenciales de empresa."""

from __future__ import annotations

import base64
import io
import json
import zipfile
from dataclasses import replace
from datetime import date
from urllib.parse import parse_qs

import httpx
import pytest
from defusedxml import ElementTree
from openpyxl import load_workbook
from typer.testing import CliRunner

from invoicebot import cli
from invoicebot.application.account_suggestion import catalog, propose
from invoicebot.domain.accounting import JournalLine
from invoicebot.domain.tax import SpotPayment, spot_payment_file
from invoicebot.errors import UserError
from invoicebot.infrastructure import retention, sire, siscont
from invoicebot.infrastructure.ai.ollama_provider import OllamaProvider
from tests.conftest import make_config

RUC = "20601234565"
TICKET = "202600000001"


def archive(name, data):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        z.writestr("directorio/", "")
        z.writestr(name, data)
    return output.getvalue()


def sire_config(tmp_path):
    return make_config(
        tmp_path,
        {
            "INVOICEBOT_SIRE_RUC": RUC,
            "INVOICEBOT_SIRE_USER": "TEST",
            "INVOICEBOT_SIRE_PASSWORD": "clave-ficticia",
            "INVOICEBOT_SIRE_CLIENT_ID": "app",
            "INVOICEBOT_SIRE_CLIENT_SECRET": "secreto-ficticio",
        },
    )


def test_sire_download(tmp_path, monkeypatch):
    monkeypatch.setattr(sire.time, "sleep", lambda _: None)
    proposal = archive("compras.txt", b"RUC|Periodo")
    statuses = iter(["No terminado", "Terminado"])

    def respond(request):
        url = request.url
        if url.host == "api-seguridad.sunat.gob.pe":
            form = parse_qs(request.content.decode())
            assert request.method == "POST" and form["scope"] == [sire.SCOPE]
            assert form["username"] == [RUC + "TEST"]
            return httpx.Response(200, json={"access_token": "prueba"})
        assert request.method == "GET" and url.host == "api-sire.sunat.gob.pe"
        assert request.headers["Authorization"] == "Bearer prueba"
        if url.path.endswith("202610/exportacioncomprobantepropuesta"):
            assert url.params["codTipoArchivo"] == "0"
            return httpx.Response(200, json={"numTicket": TICKET})
        assert url.params["numTicket"] == TICKET
        if url.path.endswith("/consultaestadotickets"):
            assert url.params["codLibro"] == "080000" and url.params["codOrigenEnvio"] == "2"
            return httpx.Response(
                200,
                json={
                    "registros": [
                        {"numTicket": "otro"},
                        {
                            "detalleTicket": {"numTicket": TICKET},
                            "perTributario": "202610",
                            "codLibro": "080000",
                            "codProceso": "10",
                            "desEstadoProceso": next(statuses),
                            "archivoReporte": [
                                {"nomArchivoReporte": "compras.zip", "codTipoAchivoReporte": "01"}
                            ],
                        },
                    ]
                },
            )
        assert url.path.endswith("/archivoreporte")
        assert url.params["codTipoArchivoReporte"] == "01"
        assert url.params["nomArchivoReporte"] == "compras.zip"
        return httpx.Response(200, content=proposal)

    assert sire.download(
        sire_config(tmp_path), RUC, "202610", attempts=2, transport=httpx.MockTransport(respond)
    ) == (TICKET, proposal)
    assert next(statuses, None) is None


@pytest.mark.parametrize(
    ("record", "message"),
    [
        ({"numTicket": "otro"}, "--ticket " + TICKET),
        ({"numTicket": TICKET, "perTributario": "202609"}, "otro periodo"),
        (
            {"numTicket": TICKET, "perTributario": "202610", "desEstadoProceso": "Rechazado"},
            "rechazó",
        ),
    ],
)
def test_sire_resume(tmp_path, record, message):
    def respond(request):
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "test"})
        assert request.url.path.endswith("/consultaestadotickets")
        return httpx.Response(200, json={"registros": [record]})

    with pytest.raises(UserError, match=message):
        sire.download(
            sire_config(tmp_path),
            RUC,
            "202610",
            ticket=TICKET,
            attempts=1,
            transport=httpx.MockTransport(respond),
        )


def test_signed_cre():
    filename, data = retention.signed_zip(retention.demo(), "R001-1", *retention.demo_certificate())
    assert filename == RUC + "-20-R001-1.zip"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        doc = ElementTree.fromstring(z.read(filename[:-4] + ".xml"))
    assert doc.findtext("cbc:TotalInvoiceAmount", namespaces=retention.NS) == "35.40"
    assert doc.findtext("sac:SUNATTotalPaid", namespaces=retention.NS) == "1144.60"
    assert doc.find(".//ds:Signature", retention.NS).attrib["Id"] == "SignatureCRE"


@pytest.mark.parametrize(
    ("reference", "code"), [("R001-1", "0"), ("R001-2", "0"), ("R001-1", "2000")]
)
def test_cre_beta_response(reference, code):
    cdr = archive(
        f"R-{RUC}-20-R001-1.xml",
        f"""
        <ApplicationResponse xmlns:cbc="{retention.NS["cbc"]}" xmlns:cac="{retention.NS["cac"]}">
        <cac:DocumentResponse><cac:Response><cbc:ReferenceID>{reference}</cbc:ReferenceID>
        <cbc:ResponseCode>{code}</cbc:ResponseCode></cac:Response></cac:DocumentResponse>
        </ApplicationResponse>""",
    )

    def respond(request):
        assert str(request.url) == retention.BETA and request.method == "POST"
        assert b"MODDATOS" in request.content
        return httpx.Response(
            200,
            content=b"<Envelope><applicationResponse>"
            + base64.b64encode(cdr)
            + b"</applicationResponse></Envelope>",
        )

    transport = httpx.MockTransport(respond)
    if reference == "R001-1" and code == "0":
        assert retention.send_demo("R001-1", transport=transport)[2] == cdr
    else:
        with pytest.raises(UserError, match="rechazada"):
            retention.send_demo("R001-1", transport=transport)


def test_beta_rejects_payment_and_duplicate(tmp_path, monkeypatch):
    monkeypatch.setattr(retention, "send_demo", lambda _: pytest.fail("Se intentó enviar"))
    args = ["taxpayers", "cre", "R001-1", "--directory", str(tmp_path), "--send-beta"]
    runner = CliRunner()
    assert runner.invoke(cli.app, [*args, "--payment-id", "1"]).exit_code == 2
    (tmp_path / f"R-{RUC}-20-R001-1.zip").touch()
    assert runner.invoke(cli.app, [*args, "--demo"]).exit_code == 2


def test_siscont():
    debit = JournalLine(
        1,
        date(2026, 10, 15),
        "=1+1",
        11800,
        0,
        "PEN",
        None,
        None,
        "20100047218",
        "01",
        "F001",
        "000001",
        None,
        "001",
        "servicio",
    )
    credit = replace(debit, account="4212", credit_cents=11800, debit_cents=0)
    usd = [
        replace(line, invoice_id=2, currency="USD", exchange_rate=4.0, original_cents=2950)
        for line in (debit, credit)
    ]
    data = siscont.vouchers(
        [debit, credit, *usd],
        {
            "INVOICEBOT_SISCONT_FIRST": "7",
            "INVOICEBOT_SISCONT_ORIGIN": "09",
            "INVOICEBOT_SISCONT_SHEET": "Diario",
        },
    )
    sheet = load_workbook(io.BytesIO(data))["Diario"]
    assert sheet.max_column == 44 and sheet["AR1"].value == "MESC"
    assert sheet["A2"].value == "09" and sheet["B3"].value == "00007"
    assert sheet["D2"].data_type == "s" and sheet["C2"].is_date
    assert sheet["E2"].value == sheet["F3"].value == 118
    assert sheet["G4"].value == "D" and sheet["B4"].value == "00008" and sheet["F5"].value == 29.5
    assert sheet["J2"].value == "F001-000001"
    with pytest.raises(UserError, match="cuadra"):
        siscont.vouchers([debit], {})
    with pytest.raises(UserError, match="plantilla"):
        siscont.vouchers([replace(debit, currency="EUR")], {})


def test_ollama_suggestion_schema():
    answers = iter(["6365", "NONE", "9999"])

    def respond(request):
        body = json.loads(request.content)
        assert body["format"]["properties"]["account"]["enum"] == ["6365", "NONE"]
        return httpx.Response(
            200, json={"done": True, "message": {"content": json.dumps({"account": next(answers)})}}
        )

    accounts = catalog('{"6365":"Internet"}')
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        provider = OllamaProvider(url="http://localhost", model="prueba", client=client)
        assert propose(provider, "Fibra", accounts) == "6365"
        assert propose(provider, "Otro", accounts) is None
        with pytest.raises(UserError, match="catálogo"):
            propose(provider, "Otro", accounts)
    with pytest.raises(UserError):
        catalog('{"S/N":1}')


def test_spot_invalid_fields():
    item = SpotPayment(
        "20100047218", "Proveedor", "00000123456", "022", 14160, "202510", "01", "F001", "1"
    )
    for payments in (
        [item, item],
        [replace(item, account="123")],
        [replace(item, period="209912")],
        [replace(item, series="B001")],
        [replace(item, number="")],
    ):
        with pytest.raises(ValueError):
            spot_payment_file(buyer_ruc=RUC, buyer_name="Cliente", lot="260001", payments=payments)


def test_sire_schedule_opt_in(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from invoicebot.application import scheduler, tasks
    from invoicebot.application.jobs import PermanentJobError
    from invoicebot.application.run_bot import current_and_previous_month

    assert all(
        s["task"] != "sire.sync" for s in scheduler.configured_schedules(sire_config(tmp_path))
    )
    cfg = make_config(
        tmp_path, {"INVOICEBOT_SCHEDULE_SIRE": "0 7 2 * *", "INVOICEBOT_SIRE_RUC": RUC}
    )
    schedule = next(s for s in scheduler.configured_schedules(cfg) if s["task"] == "sire.sync")
    assert schedule["payload"] == {}
    monkeypatch.setattr("invoicebot.application.sire.fetch", lambda ctx, **kwargs: kwargs)
    ctx = SimpleNamespace(config=cfg)
    task = tasks.registry.get("sire.sync")
    assert task.queue == "sunat" and task.max_attempts == 1
    assert task.handler(ctx, {}) == {
        "company": RUC,
        "period": current_and_previous_month(cfg.today())[1],
        "ticket": None,
        "actor": "sire.sync",
    }
    with pytest.raises(PermanentJobError):
        task.handler(ctx, {"company": "otra"})
