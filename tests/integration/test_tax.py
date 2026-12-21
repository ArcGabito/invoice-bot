"""Fase 3: SIRE, detracciones, retenciones y alertas de plazo (SQL Server real)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from invoicebot.api.app import create_app
from invoicebot.application import tax
from invoicebot.application.companies import add_company
from invoicebot.application.review import approve_invoice
from invoicebot.context import AppContext
from tests import builders
from tests.conftest import make_config

pytestmark = pytest.mark.db

SUPPLIER = "20100047218"
COMPANY = "20601234565"
HEADER = (
    "RUC|Razón social|Periodo|CAR SUNAT|Fecha de emisión|Fecha Vcto/Pago|Tipo CP/Doc.|Serie del CDP|"
    "Año|Nro CP o Doc. Nro Inicial (Rango)|Nro Final (Rango)|Tipo Doc Identidad|Nro Doc Identidad|"
    "Razón social proveedor|BI Gravado DG|IGV / IPM DG|Total CP|Moneda"
)


def proposal_line(series: str, number: str, total: str, igv: str, day: str = "15/10/2026") -> str:
    return (
        f"{COMPANY}|CLIENTE|202610|{SUPPLIER}01{series}{number}|{day}||01|{series}||{number}||6|"
        f"{SUPPLIER}|PROVEEDOR|0|{igv}|{total}|PEN"
    )


@pytest.fixture
def context(tmp_path: Path, db_env, clean_db) -> AppContext:
    ctx = AppContext(make_config(tmp_path, db_env=db_env))
    yield ctx
    ctx.close()


def _scan(ctx: AppContext, folder: Path, files: dict[str, bytes]) -> dict[str, int]:
    for name, content in files.items():
        builders.write(folder / name, content)
    assert (
        ctx.job_repository.get(ctx.jobs.enqueue("documents.scan", {"root": str(folder)}).id)[
            "status"
        ]
        == "succeeded"
    )
    with ctx.db.connect() as conn:
        return {
            r[0]: int(r[1])
            for r in conn.exec_driver_sql("SELECT series + '-' + number, id FROM invoices")
        }


def test_sire_import_and_reconciliation(context: AppContext, tmp_path: Path):
    _scan(
        context,
        tmp_path / "entrada",
        {
            "a.xml": builders.ubl_invoice(doc_id="F001-00001234"),
            "b.xml": builders.ubl_invoice(doc_id="F001-00001300"),
            "c.xml": builders.ubl_invoice(doc_id="F001-00001400"),
        },
    )
    proposal = tmp_path / "propuesta.txt"
    proposal.write_text(
        "\n".join(
            [
                HEADER,
                proposal_line("F001", "1234", "118.00", "18.00"),
                proposal_line("F001", "1400", "120.00", "18.00"),
                proposal_line("F001", "9999", "50.00", "7.63"),
            ]
        ),
        encoding="utf-8",
    )
    result = tax.import_sire_proposal(
        context, proposal, period="2026-10", company_ruc=None, created_by="t"
    )
    assert result["rows"] == 3
    data = tax.reconcile(context, period="2026-10")
    assert data["summary"] == {
        "matched": 1,
        "only_sunat": 1,
        "only_bot": 1,
        "amount": 1,
        "igv": 0,
        "date": 0,
    }
    only_bot = next(d for d in data["differences"] if d["kind"] == "only_bot")
    assert only_bot["number"] == "1300" and only_bot["invoice_id"]

    write_key, _ = context.users.create_api_key(name="contabilidad", scope="write", created_by="t")
    headers = {"authorization": f"Bearer {write_key}"}
    with TestClient(create_app(context), base_url="https://invoicebot.test") as client:
        res = client.post(
            "/api/v1/sire/proposals",
            files={"file": ("propuesta.txt", proposal.read_bytes(), "text/plain")},
            data={"period": "2026-10"},
            headers=headers,
        )
        assert res.status_code == 201, res.text
        res = client.get("/api/v1/sire/reconciliation?period=2026-10", headers=headers)
        assert res.json()["summary"]["matched"] == 1
        xlsx = client.get("/api/v1/sire/reconciliation?period=2026-10&format=xlsx", headers=headers)
        assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"
        assert (
            client.get("/api/v1/sire/reconciliation?period=2026-09", headers=headers).status_code
            == 400
        )


def test_detractions_retentions_and_alerts(context: AppContext, tmp_path: Path):
    add_company(context.companies, ruc=COMPANY, name="Cliente Demo S.A.", retention_agent=True)
    old_day = (date.today() - timedelta(days=330)).isoformat()
    ids = _scan(
        context,
        tmp_path / "entrada",
        {
            "spot.xml": builders.ubl_invoice(
                doc_id="F001-00000500",
                taxable="1200.00",
                igv="216.00",
                total="1416.00",
                detraction={"code": "022", "percent": "12.00", "amount": "170.00"},
            ),
            "grande.xml": builders.ubl_invoice(
                doc_id="F001-00000600", taxable="1000.00", igv="180.00", total="1180.00"
            ),
            "vieja.xml": builders.ubl_invoice(doc_id="F001-00000700", issue_date=old_day),
        },
    )
    spot, big, old = ids["F001-00000500"], ids["F001-00000600"], ids["F001-00000700"]
    for invoice_id in (spot, big, old):
        approve_invoice(context.review_deps(), invoice_id, user="ana", note="ok", force=True)
        context.after_review_approved(invoice_id)  # como la API y la CLI
    with context.db.connect() as conn:
        statuses = dict(conn.exec_driver_sql("SELECT id, approval_status FROM invoices").all())
    assert set(statuses.values()) == {"not_required"}, statuses

    pending = tax.pending_detractions(context)
    assert [p["invoice_id"] for p in pending] == [spot]
    assert pending[0]["deposit_cents"] == 17_000
    content = tax.detraction_payment_file(
        context, invoice_ids=[spot], lot="260001", company_ruc=COMPANY
    )
    assert content.startswith("*" + COMPANY) and "022" in content

    # Retención: solo la factura grande (la de detracción no; la vieja no supera S/ 700).
    month = date.fromisoformat("2026-10-15").strftime("%Y-%m")
    report = {
        r["invoice_id"]: r for r in tax.retention_report(context, month=month, company_ruc=COMPANY)
    }
    assert report[big]["retention_cents"] == 3540 and report[spot]["retention_cents"] == 0
    tax.set_supplier_status(context, SUPPLIER, good_taxpayer=True)
    report = {
        r["invoice_id"]: r for r in tax.retention_report(context, month=month, company_ruc=COMPANY)
    }
    assert report[big]["retention_cents"] == 0

    alerts = tax.compliance_alerts(context)
    assert alerts == {"annotation": 1, "detraction": 1}
    with context.db.connect() as conn:
        types = [r[0] for r in conn.exec_driver_sql("SELECT type FROM outbox_events")]
    assert "tax.annotation_deadline" in types and "detraction.pending" in types

    tax.record_deposit(
        context,
        invoice_id=spot,
        constancia="123456789",
        deposit_date=date.today(),
        amount_cents=17_000,
        created_by="t",
    )
    assert tax.pending_detractions(context) == []
    with pytest.raises(Exception, match="ya está registrada"):
        tax.record_deposit(
            context,
            invoice_id=spot,
            constancia="123456789",
            deposit_date=date.today(),
            amount_cents=17_000,
            created_by="t",
        )
    assert old


def test_taxpayer_without_redis(context: AppContext, tmp_path: Path):
    from sqlalchemy import select

    from invoicebot.application.taxpayers import supplier_status
    from invoicebot.domain.sunat_status import SunatResult
    from invoicebot.infrastructure.db.models import Invoice, SunatCheck, utcnow

    assert context.redis is None
    assert supplier_status(context, SUPPLIER).model_dump() == {
        "ruc": SUPPLIER,
        "sunat": None,
        "padron": None,
    }
    path = tmp_path / "agentes.txt"
    path.write_text(f"RUC|Nombre\n{SUPPLIER}|Proveedor\n", encoding="utf-8")
    assert tax.import_padron(context, path, kind="retention") == {"imported": 1}
    status = supplier_status(context, "20-10004721-8")
    assert status.padron.retention_agent and not status.padron.good_taxpayer
    assert status.padron.source == "padron:retention"
    assert status.sunat is None

    invoice_id = next(
        iter(_scan(context, tmp_path / "entrada", {"a.xml": builders.ubl_invoice()}).values())
    )
    context.repository.record_sunat_check(
        invoice_id=invoice_id, result=SunatResult("1", "00", "12")
    )
    context.repository.record_sunat_check(invoice_id=invoice_id, error=("transient", "timeout"))
    current = supplier_status(context, SUPPLIER)
    assert current.sunat.cond_domi_ruc == "12"
    assert current.padron == status.padron
    with context.db.session() as session:
        old = utcnow() - timedelta(hours=25)
        session.get(Invoice, invoice_id).sunat_checked_at = old
        session.scalar(select(SunatCheck).filter_by(status="success")).checked_at = old
    assert supplier_status(context, SUPPLIER) == status


def test_taxpayer_cli(context: AppContext, monkeypatch):
    import json

    from typer.testing import CliRunner

    from invoicebot import cli

    row = tax.set_supplier_status(context, SUPPLIER, retention_agent=True)
    assert row["good_taxpayer"] is False and row["perception_agent"] is False
    monkeypatch.setattr(cli.OPTIONS, "context", lambda: context)
    runner = CliRunner()
    result = runner.invoke(cli.app, ["--json", "taxpayers", "show", SUPPLIER])
    assert result.exit_code == 0, result.output
    status = json.loads(result.stdout)
    assert status["ruc"] == SUPPLIER and status["sunat"] is None
    assert status["padron"]["retention_agent"] is True
    assert runner.invoke(cli.app, ["taxpayers", "show", "123"]).exit_code == 2


@pytest.fixture
def cached_context(tmp_path, db_env, clean_db, redis_url):
    import secrets

    namespace = f"tax-test-{secrets.token_hex(4)}"
    ctx = AppContext(
        make_config(
            tmp_path,
            {
                "INVOICEBOT_REDIS_URL": redis_url,
                "INVOICEBOT_QUEUE_NAMESPACE": namespace,
                "INVOICEBOT_QUEUE_BACKEND": "inline",
            },
            db_env=db_env,
        )
    )
    redis = ctx.redis
    try:
        yield ctx
    finally:
        for key in redis.scan_iter(f"{namespace}:*"):
            redis.delete(key)
        redis.close()
        ctx.close()


@pytest.mark.redis
def test_taxpayer_redis_cache(cached_context, tmp_path, monkeypatch):
    from redis.exceptions import ConnectionError as RedisConnectionError
    from sqlalchemy import select

    from invoicebot.application import taxpayers
    from invoicebot.domain.sunat_status import SunatResult
    from invoicebot.infrastructure.db.models import SunatCheck, utcnow

    ctx = cached_context
    redis = ctx.redis
    namespace = ctx.config.queue.namespace
    ids = _scan(ctx, tmp_path / "entrada", {"a.xml": builders.ubl_invoice(doc_id="F001-2")})
    ctx.repository.record_sunat_check(invoice_id=ids["F001-2"], result=SunatResult("1", "10", "12"))
    with ctx.db.session() as session:
        session.scalar(select(SunatCheck)).checked_at = utcnow() - timedelta(hours=23)
    tax.set_supplier_status(ctx, SUPPLIER, good_taxpayer=True)
    job = ctx.jobs.enqueue("sunat.ruc_status", {"ruc": SUPPLIER})
    assert ctx.job_repository.get(job.id)["result"] == {"processed": True}
    (key,) = redis.scan_iter(f"{namespace}:sunat:*")
    assert 0 < redis.ttl(key) <= 3600
    with monkeypatch.context() as patch:
        patch.setattr(taxpayers, "_read_status", lambda *_: pytest.fail("No usó Redis"))
        cached = taxpayers.supplier_status(ctx, SUPPLIER)
        assert cached.sunat.estado_ruc == "10"
        assert cached.padron.good_taxpayer

    redis.set(key, b"invalid")
    assert taxpayers.supplier_status(ctx, SUPPLIER) == cached
    assert taxpayers.TaxpayerStatus.model_validate_json(redis.get(key)) == cached

    def offline(*args, **kwargs):
        raise RedisConnectionError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(redis, "get", offline)
        tax.set_supplier_status(ctx, SUPPLIER, good_taxpayer=False)
        assert not taxpayers.supplier_status(ctx, SUPPLIER).padron.good_taxpayer
    with monkeypatch.context() as patch:
        patch.setattr(redis, "set", offline)
        assert not taxpayers.supplier_status(ctx, SUPPLIER).padron.good_taxpayer
    assert not taxpayers.supplier_status(ctx, SUPPLIER).padron.good_taxpayer

    path = tmp_path / "padron.csv"
    path.write_text(f"RUC,Nombre\n{SUPPLIER},Proveedor\n", encoding="utf-8")
    tax.import_padron(ctx, path, kind="perception")
    assert taxpayers.supplier_status(ctx, SUPPLIER).padron.perception_agent


@pytest.mark.redis
def test_taxpayer_cache_respects_company_scope(cached_context, tmp_path):
    from invoicebot.domain.sunat_status import SunatResult

    ctx = cached_context
    company_a = add_company(ctx.companies, ruc=COMPANY, name="Empresa A")
    company_b = add_company(ctx.companies, ruc="20100070970", name="Empresa B")
    company_c = add_company(ctx.companies, ruc="20131312955", name="Empresa C")
    ids = _scan(
        ctx,
        tmp_path / "entrada",
        {
            "a.xml": builders.ubl_invoice(doc_id="F001-1"),
            "b.xml": builders.ubl_invoice(doc_id="F001-2", customer_ruc=company_b["ruc"]),
        },
    )
    ctx.repository.record_sunat_check(invoice_id=ids["F001-1"], result=SunatResult("1", "00", "00"))
    ctx.repository.record_sunat_check(invoice_id=ids["F001-2"], result=SunatResult("1", "10", "12"))

    def headers(company):
        key, _ = ctx.users.create_api_key(
            name=company["name"], scope="read", created_by="t", company_id=company["id"]
        )
        return {"authorization": f"Bearer {key}"}

    url = f"/api/v1/suppliers/{SUPPLIER}/tax-status"
    with TestClient(create_app(ctx), base_url="https://invoicebot.test") as client:
        a, b, c = headers(company_a), headers(company_b), headers(company_c)
        assert client.get(url, headers=a).json()["sunat"]["estado_ruc"] == "00"
        assert client.get(url, headers=b).json()["sunat"]["estado_ruc"] == "10"
        assert client.get(url, headers=c).status_code == 404
        upload, _ = ctx.users.create_api_key(
            name="escáner", scope="write", created_by="t", permissions="documents:write"
        )
        assert client.get(url, headers={"authorization": f"Bearer {upload}"}).status_code == 403
        assert client.get(url.replace(SUPPLIER, "123"), headers=a).status_code == 400
        ctx.repository.record_sunat_check(
            invoice_id=ids["F001-2"], result=SunatResult("1", "01", "00")
        )
        assert client.get(url, headers=b).json()["sunat"]["estado_ruc"] == "01"
        ctx.repository.clear_sunat_status(ids["F001-2"])
        assert client.get(url, headers=b).json()["sunat"] is None


def test_sire_api_and_adjustments(context: AppContext, tmp_path: Path, monkeypatch):
    import io
    import zipfile

    from invoicebot.application import sire
    from invoicebot.errors import UserError

    add_company(context.companies, ruc=COMPANY, name="Cliente")
    key = "F001-00001234"
    invoice_id = _scan(
        context,
        tmp_path / "entrada",
        {
            "a.xml": builders.ubl_invoice(
                doc_id=key, taxable="1000.00", igv="180.00", total="1180.00"
            )
        },
    )[key]
    line = proposal_line("F001", "00001234", "1180.00", "180.00")

    def fetch(row):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr("propuesta.txt", HEADER + "\r\n" + row)
        monkeypatch.setattr(sire, "download", lambda *a, **kw: ("202600000001", output.getvalue()))
        return sire.fetch(context, company=COMPANY, period="2026-10", actor="ana", ticket=None)

    for invalid in (line.replace(COMPANY, SUPPLIER), line.replace("202610", "202611")):
        with pytest.raises(UserError, match="RUC o periodo"):
            fetch(line + "\r\n" + invalid)
    result = fetch(line)
    assert result["rows"] == 1 and result["ticket"] == "202600000001"
    car = SUPPLIER + "01F0010000001234"
    change = f"{invoice_id}={car}"

    def export(*changes):
        return sire.adjustments(
            context,
            company=COMPANY,
            period="2026-10",
            sequence=1,
            changes=list(changes),
            classification="5",
        )

    approve_invoice(context.review_deps(), invoice_id, user="ana", note="ok", force=True)
    name, data = export(change)
    assert name == "LE206012345652026100008040003111201.TXT"
    assert data.endswith(b"|\r\n")
    fields = data.decode()[:-3].split("|")
    assert len(fields) == 37
    assert fields[:5] == [COMPANY, "Cliente", "202610", "", "15/10/2026"]
    assert fields[14:16] == ["1000.00", "180.00"]
    assert fields[24:26] == ["1180.00", "PEN"]
    assert fields[32] == "5" and fields[36] == car
    with pytest.raises(UserError, match="repetir"):
        export(change, change)
    with pytest.raises(UserError, match="27"):
        export(f"{invoice_id}=123")
