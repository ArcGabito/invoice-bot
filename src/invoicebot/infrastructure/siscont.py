"""Asientos de provisión para Carga masiva → Importa desde Excel → Voucher (vouApp)."""

from __future__ import annotations

import io
import re
from collections.abc import Mapping
from decimal import Decimal

from openpyxl import Workbook

from invoicebot.domain.accounting import JournalLine
from invoicebot.errors import UserError

HEADERS = (
    "ORIGEN",
    "NUM. VOUCHER",
    "FECHA",
    "CUENTA",
    "MONTO DEBE",
    "MONTO HABER",
    "MONEDA (S/D)",
    "T. CAMBIO",
    "DOC",
    "NUM. DOC",
    "FEC. DOC",
    "FEC. VEN",
    "COD. PROV. CLIE",
    "C. COSTO",
    "PRESUPUESTO",
    "F. EFECTIVO",
    "GLOSA",
    "LIBRO C/V/R",
    *(f"MTO. NETO {n}" for n in range(1, 10)),
    "MTO. IGV",
    "REF. DOC",
    "REF. NUM. DOC",
    "REF. FECHA",
    "D. NUMERO",
    "D. FECHA",
    "RUC",
    "R. SOCIAL",
    "TIPO",
    "TIP. DOC. IDEN",
    "MEDIO DE PAGO",
    "APELLIDO 1",
    "APELLIDO 2",
    "NOMBRE",
    "T. BIEN",
    "REF. MONTO",
    "MESC",
)


def vouchers(lines: list[JournalLine], env: Mapping[str, str]) -> bytes:
    origin = env.get("INVOICEBOT_SISCONT_ORIGIN", "01")
    first = env.get("INVOICEBOT_SISCONT_FIRST", "1")
    title = env.get("INVOICEBOT_SISCONT_SHEET", "vouApp")
    if (
        not re.fullmatch("[0-9A-Za-z]{2}", origin)
        or not re.fullmatch("[0-9]{1,5}", first)
        or not int(first)
        or not re.fullmatch(r"[\w .-]{1,31}", title)
    ):
        raise UserError("Revisa origen, correlativo inicial y hoja de Siscont")
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = title
    sheet.append(HEADERS)
    numbers: dict[int, int] = {}
    balances: dict[int, int] = {}
    for index, line in enumerate(lines, 2):
        number = numbers.setdefault(line.invoice_id, int(first) + len(numbers))
        document = f"{line.series}-{line.number}"
        if (
            number > 99999
            or not 1 <= len(line.account) <= 10
            or len(line.cost_center or "") > 10
            or len(document) > 20
            or len(line.supplier_ruc) > 11
            or len(line.document_type) != 2
            or line.currency not in ("PEN", "USD")
            or (line.currency == "USD" and not line.exchange_rate)
        ):
            raise UserError(f"Factura #{line.invoice_id} fuera de la plantilla de Siscont")
        amount = line.debit_cents or line.credit_cents
        if line.currency == "USD":
            if line.original_cents is None:
                raise UserError("Falta el importe original en dólares")
            amount = line.original_cents
        if amount < 0 or (line.debit_cents and line.credit_cents) or amount >= 10**12:
            raise UserError("Importe de voucher no válido")
        balances[number] = balances.get(number, 0) + (amount if line.debit_cents else -amount)
        money = Decimal(amount) / 100
        glosa = re.sub(r"[^\w ]", " ", line.description).strip()[:60]
        row = [
            origin,
            f"{number:05d}",
            line.entry_date,
            line.account,
            money if line.debit_cents else None,
            money if line.credit_cents else None,
            "S" if line.currency == "PEN" else "D",
            line.exchange_rate,
            line.document_type,
            document,
            line.entry_date,
            line.due_date,
            line.supplier_ruc,
            line.cost_center,
            None,
            None,
            glosa,
        ]
        # Asiento contable, sin duplicar el registro tributario de compras.
        row.extend([None] * (len(HEADERS) - len(row)))
        sheet.append(row)
        for cell in (sheet.cell(index, col) for col in range(1, len(row) + 1)):
            if isinstance(cell.value, str):
                cell.data_type = "s"
            elif cell.is_date:
                cell.number_format = "dd/mm/yyyy"
            elif cell.column in (5, 6):
                cell.number_format = "0.00"
    if any(balances.values()):
        raise UserError("El voucher no cuadra en la moneda de origen")
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()
