"""Prueba opcional de extremo a extremo con Ollama y un PDF sintético sin XML."""

from __future__ import annotations

import os

import pytest

from invoicebot.application.processing import scan_invoices
from invoicebot.context import AppContext
from tests import builders
from tests.conftest import make_config

URL = os.environ.get("INVOICEBOT_TEST_OLLAMA_URL")


@pytest.mark.db
@pytest.mark.skipif(not URL, reason="Define INVOICEBOT_TEST_OLLAMA_URL para probar Ollama real")
def test_ollama_pdf(tmp_path, db_env, clean_db):
    config = make_config(
        tmp_path,
        {
            "INVOICEBOT_AI_PROVIDER": "ollama",
            "INVOICEBOT_OLLAMA_URL": str(URL),
            "INVOICEBOT_OLLAMA_MODEL": os.getenv("INVOICEBOT_TEST_OLLAMA_MODEL", "qwen3.5:4b"),
        },
        db_env=db_env,
    )
    ctx = AppContext(config)
    try:
        inbox = tmp_path / "pdf"
        builders.write(inbox / "factura.pdf", builders.invoice_pdf())
        summary = scan_invoices(ctx.deps, root=str(inbox))
        assert summary.extracted == summary.valid == 1, summary
        rows, count = ctx.repository.search_invoices()
        assert count == 1
        invoice = ctx.repository.get_invoice_detail(rows[0]["invoice_id"])
        assert invoice["supplier_ruc"] == "20100047218"
        assert invoice["customer_ruc"] == "20601234565"
        assert invoice["series"] == "F001" and int(invoice["number"]) == 777
        assert invoice["total_cents"] == 23600
        assert invoice["igv_cents"] == 3600
        assert scan_invoices(ctx.deps, root=str(inbox)).already_processed == 1
    finally:
        ctx.close()
