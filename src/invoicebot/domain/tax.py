"""Reglas tributarias de cuentas por pagar (Perú): SIRE, detracciones, retenciones y plazos.

Funciones puras, sin base de datos. Los importes van en céntimos.

> Los porcentajes, montos mínimos y formatos de archivo son los vigentes a la fecha de
> esta versión. SUNAT los cambia por resolución: revísalos antes de usarlos en producción.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date

# --- Claves de comprobante ------------------------------------------------------------


def document_key(
    supplier_ruc: str | None, document_type: str | None, series: str | None, number: str | None
) -> tuple[str, str, str, str]:
    """Clave para cruzar comprobantes: el número sin ceros a la izquierda ("00001234" = "1234")."""
    return (
        (supplier_ruc or "").strip(),
        (document_type or "").strip().zfill(2),
        (series or "").strip().upper(),
        (number or "").strip().lstrip("0") or "0",
    )


# --- SIRE: cruce con la propuesta del Registro de Compras --------------------------------


@dataclass(frozen=True)
class Voucher:
    """Un comprobante, venga de la propuesta de SUNAT o de InvoiceBot."""

    supplier_ruc: str | None
    document_type: str | None
    series: str | None
    number: str | None
    issue_date: date | None
    total_cents: int | None
    igv_cents: int | None
    currency: str | None = "PEN"
    ref: int | None = None

    @property
    def key(self) -> tuple[str, str, str, str]:
        return document_key(self.supplier_ruc, self.document_type, self.series, self.number)


@dataclass
class Difference:
    key: tuple[str, str, str, str]
    #: only_sunat | only_bot | amount | igv | date
    kind: str
    message: str
    sunat: Voucher | None = None
    bot: Voucher | None = None


@dataclass
class Reconciliation:
    matched: int = 0
    differences: list[Difference] = field(default_factory=list)

    def count(self, kind: str) -> int:
        return sum(1 for d in self.differences if d.kind == kind)

    def summary(self) -> dict[str, int]:
        kinds = ("only_sunat", "only_bot", "amount", "igv", "date")
        return {"matched": self.matched, **{k: self.count(k) for k in kinds}}


def reconcile_sire(
    proposal: Iterable[Voucher], registered: Iterable[Voucher], *, tolerance_cents: int = 1
) -> Reconciliation:
    """Cruza la propuesta del RCE de SUNAT con los comprobantes de InvoiceBot.

    - ``only_sunat``: SUNAT lo tiene y InvoiceBot no (pedir el comprobante al proveedor).
    - ``only_bot``: InvoiceBot lo tiene y la propuesta no (otro periodo, anulado o aún no
      informado por el proveedor: revisarlo antes de anotarlo).
    - ``amount`` / ``igv`` / ``date``: están en los dos, con datos distintos.
    """
    result = Reconciliation()
    sunat = {v.key: v for v in proposal}
    bot = {v.key: v for v in registered}
    for key, s in sunat.items():
        b = bot.get(key)
        if b is None:
            result.differences.append(
                Difference(key, "only_sunat", "Está en la propuesta de SUNAT y no en InvoiceBot", s)
            )
            continue
        found = False
        if (
            s.total_cents is not None
            and b.total_cents is not None
            and abs(s.total_cents - b.total_cents) > tolerance_cents
        ):
            result.differences.append(
                Difference(key, "amount", "El total no coincide con el de SUNAT", s, b)
            )
            found = True
        if (
            s.igv_cents is not None
            and b.igv_cents is not None
            and abs(s.igv_cents - b.igv_cents) > tolerance_cents
        ):
            result.differences.append(
                Difference(key, "igv", "El IGV no coincide con el de SUNAT", s, b)
            )
            found = True
        if s.issue_date and b.issue_date and s.issue_date != b.issue_date:
            result.differences.append(
                Difference(key, "date", "La fecha de emisión no coincide con la de SUNAT", s, b)
            )
            found = True
        if not found:
            result.matched += 1
    for key, b in bot.items():
        if key not in sunat:
            result.differences.append(
                Difference(
                    key, "only_bot", "Está en InvoiceBot y no en la propuesta de SUNAT", None, b
                )
            )
    return result


# --- Lectura de la propuesta (encabezados en lugar de posiciones) --------------------------


def _norm(value: str) -> str:
    plain = unicodedata.normalize("NFD", value)
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", plain.lower()).strip()


#: Encabezado normalizado (contiene) → campo. El primero que coincide gana, en este orden.
PROPOSAL_COLUMNS: Sequence[tuple[str, str]] = (
    ("car sunat", "car"),
    ("fecha de emision", "issue_date"),
    ("fecha emision", "issue_date"),
    ("tipo cp", "document_type"),
    ("tipo de comprobante", "document_type"),
    ("serie", "series"),
    ("nro cp", "number"),
    ("numero de comprobante", "number"),
    ("nro doc identidad", "supplier_ruc"),
    ("numero de documento de identidad", "supplier_ruc"),
    ("ruc del proveedor", "supplier_ruc"),
    ("igv", "igv"),
    ("total cp", "total"),
    ("importe total", "total"),
    ("moneda", "currency"),
)


def map_proposal_header(header: Sequence[str]) -> dict[str, int]:
    """Columnas de la propuesta por su nombre. Lanza ValueError si falta una esencial."""
    mapping: dict[str, int] = {}
    for index, raw in enumerate(header):
        name = _norm(raw)
        for needle, field_name in PROPOSAL_COLUMNS:
            if field_name not in mapping and needle in name:
                # "IGV" aparece en varias columnas (DG, DGNG, DNG): vale la primera.
                mapping[field_name] = index
                break
    missing = {"document_type", "series", "number", "supplier_ruc", "total"} - set(mapping)
    if missing:
        raise ValueError(
            "La propuesta no tiene las columnas: "
            + ", ".join(sorted(missing))
            + " (¿es el archivo de exportación del RCE con encabezados?)"
        )
    return mapping


# --- Detracciones (SPOT) ----------------------------------------------------------------


def detraction_deposit_amount(amount_cents: int | None) -> int:
    """El depósito de detracción se hace en soles enteros, redondeado (sin decimales)."""
    if not amount_cents:
        return 0
    return int((amount_cents + 50) // 100) * 100


@dataclass(frozen=True)
class SpotPayment:
    supplier_ruc: str
    supplier_name: str
    account: str
    service_code: str
    amount_cents: int
    period: str  # AAAAMM
    document_type: str
    series: str
    number: str


def spot_payment_file(
    *, buyer_ruc: str, buyer_name: str, lot: str, payments: Sequence[SpotPayment]
) -> str:
    """SUNAT, instructivo de pago masivo v3, 5.3.1 caso 1 (adquirente, internet)."""
    from invoicebot.domain.ruc import validate_ruc

    def require(pattern: str, value: str, name: str) -> None:
        if not re.fullmatch(pattern, value or "", re.ASCII):
            raise ValueError(f"Formato incorrecto de {name}")

    require(r"[0-9]{6}", lot, "lote AANNNN")
    if not payments or not validate_ruc(buyer_ruc).valid:
        raise ValueError("Se necesitan un adquirente válido y al menos una detracción")
    plain = unicodedata.normalize("NFD", buyer_name.upper())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    name = re.sub(r"[^A-Z0-9 &.,-]", " ", plain).strip()[:35]
    if not name:
        raise ValueError("Falta la razón social del adquirente")
    total = 0
    details = []
    seen = set()
    for p in payments:
        account = re.sub(r"[- ]", "", p.account)
        require(r"[0-9]{11}", account, "cuenta de detracciones")
        require(r"[0-9]{1,3}", p.service_code, "código de bien o servicio")
        require(r"[0-9]{4}(0[1-9]|1[0-2])", p.period, "periodo")
        if p.period < "200409" or p.period > date.today().strftime("%Y%m"):
            raise ValueError("Periodo fuera del rango de depósitos")
        if not validate_ruc(p.supplier_ruc).valid or not int(p.service_code) or not int(account):
            raise ValueError("Revisa RUC, código y cuenta del proveedor")
        require(r"[A-Z0-9]{1,4}", p.series.upper(), "serie")
        require(r"[0-9]+", p.number, "número")
        kind = "01" if p.document_type in ("08", "12") else p.document_type
        require(r"01|03", kind, "tipo de comprobante para la operación 01")
        series = p.series.upper()
        if p.document_type == "01":
            require(r"[0-9]{1,4}|E001|F[A-Z0-9]{3}", series, "serie de factura")
        elif kind == "03":
            if int(p.service_code) != 40:
                raise ValueError("Solo se admite boleta para el bien 040 en este perfil")
            require(r"[0-9]{1,4}|B[A-Z0-9]{3}", series, "serie de boleta")
        else:
            require(r"[0-9]{1,4}", series, "serie de nota o ticket")
        amount = detraction_deposit_amount(p.amount_cents)
        total += amount
        if amount <= 0 or total >= 10**15:
            raise ValueError("Importe de detracción fuera de rango")
        doc = kind + p.series.upper().zfill(4) + p.number.zfill(8)[-8:]
        key = (p.supplier_ruc, doc)
        if key in seen:
            raise ValueError("Comprobante repetido en el lote")
        seen.add(key)
        details.append(
            "6"
            + p.supplier_ruc
            + " " * 35
            + "0" * 9
            + p.service_code.zfill(3)
            + account
            + f"{amount:015d}"
            + "01"
            + p.period
            + doc
        )
    header = f"*{buyer_ruc}{name:35}{lot}{total:015d}"
    content = "\r\n".join([header, *details]) + "\r\n"
    if len(content.encode("ascii")) > 200_000:
        raise ValueError("El archivo supera 200 000 bytes. Divide el lote.")
    return content


# --- Retenciones del IGV ------------------------------------------------------------------

RETENTION_RATE = 0.03
#: No se retiene si el importe de la operación no supera S/ 700.
RETENTION_THRESHOLD_CENTS = 70_000


@dataclass(frozen=True)
class RetentionCase:
    buyer_is_agent: bool
    supplier_is_agent: bool
    supplier_good_taxpayer: bool
    supplier_perception_agent: bool
    subject_to_detraction: bool
    document_type: str | None
    total_pen_cents: int


def retention_cents(case: RetentionCase) -> tuple[int, str]:
    """(importe a retener, motivo). 0 con el motivo cuando no corresponde."""
    if not case.buyer_is_agent:
        return 0, "la empresa no es agente de retención"
    if case.document_type not in ("01", "08"):
        return 0, "solo facturas y notas de débito"
    if case.subject_to_detraction:
        return 0, "la operación está sujeta a detracción"
    if case.supplier_is_agent or case.supplier_good_taxpayer or case.supplier_perception_agent:
        return 0, "el proveedor es agente o buen contribuyente"
    if case.total_pen_cents <= RETENTION_THRESHOLD_CENTS:
        return 0, "el importe no supera S/ 700"
    return round(case.total_pen_cents * RETENTION_RATE), "3 % del importe total"


# --- Plazos del crédito fiscal -----------------------------------------------------------


def annotation_deadline(issue_date: date) -> date:
    """Último día del periodo en que aún puede anotarse el comprobante para usar el crédito
    fiscal: el duodécimo periodo siguiente al de emisión."""
    month = issue_date.month - 1 + 12
    year = issue_date.year + month // 12
    month = month % 12 + 1
    following = date(year + (month == 12), month % 12 + 1, 1)
    return date.fromordinal(following.toordinal() - 1)
