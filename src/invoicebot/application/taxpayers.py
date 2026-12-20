"""Estado reciente del RUC y padrones locales, solo para consulta de proveedores."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from pydantic import AwareDatetime, BaseModel, ConfigDict
from redis.exceptions import RedisError
from sqlalchemy import literal, select

from invoicebot.application.companies import check_ruc
from invoicebot.infrastructure.db.connection import COMPANY_SCOPE
from invoicebot.infrastructure.db.models import Invoice, SunatCheck, SupplierTaxStatus, utcnow

if TYPE_CHECKING:
    from invoicebot.context import AppContext

MAX_AGE = timedelta(hours=24)


class RucStatus(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    estado_ruc: str | None
    cond_domi_ruc: str | None
    checked_at: AwareDatetime


class Padron(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    good_taxpayer: bool
    retention_agent: bool
    perception_agent: bool
    source: str
    updated_at: AwareDatetime


class TaxpayerStatus(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    ruc: str
    sunat: RucStatus | None
    padron: Padron | None


def _read_status(ctx: AppContext, ruc: str, invoice_id: int | None) -> TaxpayerStatus:
    sunat = None
    padron = None
    with ctx.db.session() as session:
        if invoice_id is not None:
            # Revalidar el RUC y la visibilidad si hubo una corrección concurrente.
            check = session.execute(
                select(SunatCheck.estado_ruc, SunatCheck.cond_domi_ruc, SunatCheck.checked_at)
                .join(Invoice, Invoice.id == SunatCheck.invoice_id)
                .where(
                    Invoice.id == invoice_id,
                    Invoice.supplier_ruc == ruc,
                    Invoice.sunat_checked_at.is_not(None),
                    SunatCheck.status == "success",
                    SunatCheck.checked_at > utcnow() - MAX_AGE,
                )
                .order_by(SunatCheck.checked_at.desc(), SunatCheck.id.desc())
                .limit(1)
            ).first()
            if check and (check.estado_ruc or check.cond_domi_ruc):
                sunat = RucStatus(
                    estado_ruc=check.estado_ruc,
                    cond_domi_ruc=check.cond_domi_ruc,
                    checked_at=check.checked_at.replace(tzinfo=UTC),
                )
        row = session.get(SupplierTaxStatus, ruc)
        if row:
            padron = Padron(
                good_taxpayer=row.good_taxpayer,
                retention_agent=row.retention_agent,
                perception_agent=row.perception_agent,
                source=row.source,
                updated_at=row.updated_at.replace(tzinfo=UTC),
            )
    return TaxpayerStatus(ruc=ruc, sunat=sunat, padron=padron)


def supplier_status(ctx: AppContext, ruc: str) -> TaxpayerStatus | None:
    """SQL Server decide el alcance y la versión incluso cuando Redis tiene la ficha."""
    ruc = check_ruc(ruc)
    supplier = select(literal(ruc).label("ruc")).subquery()
    invoice_id: int | None  # El LEFT JOIN permite consultar un padrón sin facturas.
    updated: datetime | None
    with ctx.db.session() as session:
        invoice_id, checked, updated = session.execute(
            select(Invoice.id, Invoice.sunat_checked_at, SupplierTaxStatus.updated_at)
            .select_from(supplier)
            .outerjoin(Invoice, Invoice.supplier_ruc == supplier.c.ruc)
            .outerjoin(SupplierTaxStatus, SupplierTaxStatus.ruc == supplier.c.ruc)
            .order_by(Invoice.sunat_checked_at.desc(), Invoice.id.desc())
            .limit(1)
        ).one()
    if invoice_id is None and COMPANY_SCOPE.get() is not None:
        return None

    # Una reverificación, corrección o carga de padrón cambia la clave incluso
    # si Redis estaba caído al confirmar la transacción. Las claves viejas caducan.
    if checked is None or checked <= utcnow() - MAX_AGE:
        invoice_id = checked = None
    if updated is None and checked is None:
        return TaxpayerStatus(ruc=ruc, sunat=None, padron=None)
    if ctx.redis is None:
        return _read_status(ctx, ruc, invoice_id)

    key = (
        f"{ctx.config.queue.namespace}:sunat:v1:{ctx.db.name}:{ruc}:"
        f"{invoice_id}:{checked}:{updated}"
    )
    try:
        raw = ctx.redis.get(key)
        if raw is not None:
            cached = TaxpayerStatus.model_validate_json(raw)
            if cached.ruc == ruc and (
                cached.sunat is None or cached.sunat.checked_at > datetime.now(UTC) - MAX_AGE
            ):
                return cached
    except RedisError:
        ctx.logger.warning("Redis no disponible para consultar el RUC, se usará SQL Server")
        return _read_status(ctx, ruc, invoice_id)
    except ValueError:
        ctx.logger.warning("Ficha de RUC no válida en Redis, se regenerará desde SQL Server")

    status = _read_status(ctx, ruc, invoice_id)
    ttl = MAX_AGE
    if status.sunat:
        ttl = min(ttl, status.sunat.checked_at + MAX_AGE - datetime.now(UTC))
    if (status.sunat or status.padron) and ttl.total_seconds() >= 1:
        try:
            ctx.redis.set(key, status.model_dump_json(), ex=int(ttl.total_seconds()))
        except RedisError:
            ctx.logger.warning("No se pudo guardar la ficha del RUC en Redis")
    return status
