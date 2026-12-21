"""Importación autenticada y ajustes posteriores del registro de compras 8.4."""

from __future__ import annotations

import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from invoicebot.application.companies import require_company
from invoicebot.application.tax import check_period, import_sire_proposal
from invoicebot.context import AppContext
from invoicebot.domain.ruc import validate_ruc
from invoicebot.errors import UserError
from invoicebot.infrastructure.db.models import Invoice
from invoicebot.infrastructure.sire import download
from invoicebot.money import format_cents


def fetch(
    ctx: AppContext, *, company: str, period: str, ticket: str | None, actor: str
) -> dict[str, Any]:
    require_company(ctx.companies, company)
    period = check_period(period)
    number, content = download(ctx.config, company, period, ticket=ticket)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / f"RCE-{company}-{period}-{number}.zip"
        path.write_bytes(content)
        try:
            result = import_sire_proposal(
                ctx, path, period=period, company_ruc=company, created_by=actor, source="api"
            )
        except (zipfile.BadZipFile, RuntimeError, ValueError) as exc:
            raise UserError("La propuesta descargada no es un ZIP de compras válido") from exc
    return {**result, "ticket": number}


def adjustment_line(
    invoice: Invoice, *, ruc: str, name: str, period: str, car: str, classification: str
) -> str:
    """Anexo 12, facturas nacionales en PEN, IGV destinado a operaciones gravadas."""
    if (
        invoice.customer_ruc != ruc
        or not invoice.supplier_name
        or not invoice.series
        or not invoice.number
        or not invoice.supplier_ruc
        or not invoice.issue_date
        or invoice.issue_date.strftime("%Y%m") > period
        or invoice.review_status != "approved"
        or invoice.document_type != "01"
        or invoice.currency != "PEN"
        or not validate_ruc(invoice.supplier_ruc).valid
        or not re.fullmatch("[0-9]{1,8}", invoice.number)
        or not re.fullmatch("[A-Z0-9]{1,4}", invoice.series)
    ):
        raise UserError(
            "Se requiere una factura nacional aprobada en PEN con fecha e identificación válidas"
        )
    for business_name in (name, invoice.supplier_name):
        if (
            not 1 <= len(business_name.strip()) <= 1500
            or not business_name.isprintable()
            or any(c in business_name for c in ("|", "/", "\\"))
        ):
            raise UserError("Revisa los caracteres de la razón social para el RCE")
    if not re.fullmatch("[A-Za-z0-9]{27}", car):
        raise UserError("Indica el CAR original de 27 caracteres del RCE ya generado")
    if not re.fullmatch("[1-5]?", classification):
        raise UserError("La clasificación de bienes y servicios debe ser 1 a 5 o vacía")
    base, igv, total = invoice.taxable_amount_cents, invoice.igv_cents, invoice.total_cents
    exempt = (invoice.exempt_amount_cents or 0) + (invoice.unaffected_amount_cents or 0)
    other = (invoice.other_charges_cents or 0) + (invoice.other_taxes_cents or 0)
    bag = invoice.icbper_cents or 0
    if (
        base is None
        or igv is None
        or not total
        or total >= 10**14
        or min(base, igv, exempt, other, bag) < 0
        or invoice.isc_cents
        or invoice.prepaid_amount_cents
        or base + igv + exempt + bag + other != total
    ):
        raise UserError("Importes incompletos, sin cuadrar o fuera del perfil de ajuste")
    fields = [
        ruc,
        name,
        period,
        "",
        invoice.issue_date.strftime("%d/%m/%Y"),
        "",
        "01",
        invoice.series,
        "",
        invoice.number,
        "",
        "6",
        invoice.supplier_ruc,
        invoice.supplier_name,
        *map(format_cents, [base, igv, 0, 0, 0, 0, exempt, 0, bag, other, total]),
        "PEN",
        "",
        "",
        "",
        "",
        "",
        "",
        classification,
        "",
        "",
        "0.00",
        car,
    ]
    if any(any(c in value for c in "|\n\r") for value in fields):
        raise UserError("Un campo contiene un separador o salto de línea")
    return "|".join(fields) + "|\r\n"


def adjustments(
    ctx: AppContext,
    *,
    company: str,
    period: str,
    sequence: int,
    changes: list[str],
    classification: str = "",
) -> tuple[str, bytes]:
    period = check_period(period)
    buyer = require_company(ctx.companies, company)
    if not changes or not 1 <= sequence <= 99:
        raise UserError("Indica los ajustes y un correlativo de 1 a 99")
    seen_ids: set[int] = set()
    seen_cars: set[str] = set()
    lines = []
    with ctx.db.session() as session:
        for change in changes:
            key, _, car = change.partition("=")
            if not re.fullmatch("[0-9]{1,10}", key) or int(key) in seen_ids or car in seen_cars:
                raise UserError("Usa ID=CAR original sin repetir facturas ni CAR")
            seen_ids.add(int(key))
            seen_cars.add(car)
            invoice = session.get(Invoice, int(key))
            if invoice is None or invoice.company_id != buyer["id"]:
                raise UserError("La factura no corresponde a la empresa seleccionada")
            lines.append(
                adjustment_line(
                    invoice,
                    ruc=company,
                    name=buyer["name"],
                    period=period,
                    car=car,
                    classification=classification,
                )
            )
    filename = f"LE{company}{period}00080400031112{sequence:02d}.TXT"
    return filename, "".join(lines).encode("utf-8")
