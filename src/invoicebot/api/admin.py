"""Administración de la instalación. Solo sesiones de administrador sin límite de empresa."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.exc import IntegrityError

from invoicebot.api.security import Principal, principal_dependency
from invoicebot.application import insights, scheduler
from invoicebot.application.users import add_user, reset_password
from invoicebot.application.verify_ai import verify_extraction
from invoicebot.context import AppContext
from invoicebot.domain import access
from invoicebot.domain.cron import CronError, parse_cron
from invoicebot.errors import ExtractionError, LockedError, UserError
from invoicebot.infrastructure.ai.factory import create_ai_provider
from invoicebot.infrastructure.ai.settings import (
    AISettings,
    normalize_endpoint,
    save_settings,
    validate,
)
from invoicebot.infrastructure.db.lock import run_lock

router = APIRouter(prefix="/api/v1/admin", tags=["administración"])


def require_admin(principal: Annotated[Principal, Depends(principal_dependency)]) -> Principal:
    if (
        principal.kind != "user"
        or not principal.can(access.ADMIN)
        or principal.company_ids is not None
    ):
        raise HTTPException(403, "Se requiere un administrador de todas las empresas")
    return principal


Admin = Annotated[Principal, Depends(require_admin)]


class AccessBody(BaseModel):
    role: str
    company_ids: list[int] | None = Field(max_length=1000)


class NewUser(AccessBody):
    username: str = Field(min_length=2, max_length=40)
    display_name: str = Field(min_length=1, max_length=100)


class UpdateAccess(AccessBody):
    active: bool


class ScheduleBody(BaseModel, extra="forbid"):
    cron: str = Field(min_length=1, max_length=100, pattern=r"^[0-9*/ ,\-]+$")
    enabled: bool


def _check_access(ctx: AppContext, body: AccessBody) -> None:
    if body.role not in access.ROLES:
        raise UserError("Rol desconocido")
    if body.company_ids is None:
        return
    if body.role == "admin":
        raise UserError("El administrador del panel requiere acceso a todas las empresas")
    ids = set(body.company_ids)
    if not ids or len(ids) != len(body.company_ids):
        raise UserError("Selecciona una o más empresas sin repetir")
    if len(ctx.companies.list_companies(ids=list(ids))) != len(ids):
        raise UserError("Una de las empresas no existe")


@router.get("/users")
def users(request: Request, _: Admin) -> dict[str, Any]:
    return {"items": request.app.state.context.users.list_access()}


@router.post("/users", status_code=201)
def create_user(request: Request, body: NewUser, principal: Admin) -> dict[str, Any]:
    ctx: AppContext = request.app.state.context
    _check_access(ctx, body)
    try:
        created = add_user(ctx.users, **body.model_dump())
    except IntegrityError as error:
        raise HTTPException(409, "Verifica el nombre de usuario y las empresas") from error
    ctx.logger.info("Alta de usuario %s por %s", created.user["username"], principal.signature)
    return {"username": created.user["username"], "password": created.password}


@router.put("/users/{user_id}/access")
def change_access(
    request: Request, user_id: int, body: UpdateAccess, principal: Admin
) -> dict[str, bool]:
    ctx: AppContext = request.app.state.context
    if principal.user_id == user_id:
        raise HTTPException(409, "No puedes modificar tu propio acceso")
    if ctx.users.get_by_id(user_id) is None:
        raise HTTPException(404, "Usuario no encontrado")
    _check_access(ctx, body)
    ctx.users.update_access(user_id, **body.model_dump())
    ctx.logger.info(
        "Acceso de usuario #%s actualizado por %s (rol %s, activo %s, empresas %s)",
        user_id,
        principal.signature,
        body.role,
        body.active,
        body.company_ids,
    )
    return {"ok": True}


@router.post("/users/{user_id}/reset-password")
def reset_user(request: Request, user_id: int, principal: Admin) -> dict[str, str]:
    ctx: AppContext = request.app.state.context
    user = ctx.users.get_by_id(user_id)
    if not user:
        raise HTTPException(404, "Usuario no encontrado")
    if user_id == principal.user_id or user["auth_provider"] != "local" or not user["active"]:
        raise HTTPException(409, "Selecciona otra cuenta local activa")
    result = reset_password(ctx.users, user["username"])
    ctx.logger.info("Contraseña de usuario #%s restablecida por %s", user_id, principal.signature)
    return {"password": result.password}


@router.put("/schedules/{name}")
def update_schedule(
    request: Request, name: str, body: ScheduleBody, principal: Admin
) -> dict[str, bool]:
    ctx: AppContext = request.app.state.context
    cron = " ".join(body.cron.split())
    try:
        next_at = parse_cron(cron).next_after(datetime.now(UTC), ctx.config.timezone)
    except CronError as error:
        raise UserError(str(error)) from error
    # Un tick concurrente podría volver a escribir la próxima fecha con el horario anterior.
    with run_lock(ctx.db, scheduler.SCHEDULER_LOCK):
        if not ctx.job_repository.set_schedule_enabled(
            name, body.enabled, cron=cron, next_at=next_at if body.enabled else None
        ):
            raise HTTPException(404, "Programación no encontrada")
    ctx.logger.info(
        "Horario %s actualizado por %s (cron %s, activo %s)",
        name,
        principal.signature,
        cron,
        body.enabled,
    )
    return {"ok": True}


@router.get("/overview")
def overview(
    request: Request,
    _: Admin,
    month: Annotated[str, Query(pattern=r"^[1-9]\d{3}-(0[1-9]|1[0-2])$")],
    company_id: int | None = None,
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.context
    if month == "9999-12":
        raise UserError("Periodo fuera de rango")
    if company_id is not None and not ctx.companies.get(company_id):
        raise HTTPException(404, "Empresa no encontrada")
    return insights.kpis(
        ctx, month=month, company_ids=(company_id,) if company_id is not None else None
    )


@router.get("/services")
def services(request: Request, _: Admin) -> dict[str, Any]:
    ctx: AppContext = request.app.state.context
    try:
        ctx.queue.ping()
        queue_ok = True
    except Exception:
        queue_ok = False
    config = ctx.config
    active = ctx.ai_settings
    return {
        "queue": config.queue.backend,
        "queue_ok": queue_ok,
        "provider": active.provider,
        "model": active.model,
        "ai": active.public(),
        "ollama_base": normalize_endpoint("ollama", config.ollama.url, config),
        "ollama_model": config.ollama.model,
        "sunat": config.sunat.enabled,
        "mail": config.mail.provider,
        "sso": config.oidc.enabled,
        "jobs": ctx.job_repository.counts(),
    }


class AISettingsBody(BaseModel, extra="forbid"):
    provider: Literal["ollama", "azure", "compatible"]
    endpoint: str = Field(min_length=1, max_length=512)
    model: str = Field(min_length=1, max_length=128)
    auth: Literal["none", "api_key", "managed_identity"]
    api_key: SecretStr | None = Field(default=None, max_length=4096)
    revision: int = Field(ge=0)

    def resolve(self, request: Request, ctx: AppContext) -> AISettings:
        active = ctx.ai_settings
        if self.revision != active.revision:
            raise LockedError("Otro administrador modificó la configuración. Vuelve a cargarla.")
        endpoint = normalize_endpoint(self.provider, self.endpoint, ctx.config)
        key = None
        if self.auth == "api_key":
            if request.url.scheme != "https" and request.url.hostname not in (
                "localhost",
                "127.0.0.1",
                "::1",
            ):
                raise HTTPException(403, "Abre el panel por HTTPS para gestionar claves")
            key = self.api_key.get_secret_value().strip() if self.api_key else None
            if not key and (self.provider, endpoint) == (active.provider, active.endpoint):
                key = active.api_key
        elif self.api_key:
            raise UserError("Elige autenticación por API key para enviar una clave")
        candidate = AISettings(
            self.provider, endpoint, self.model.strip(), self.auth, key, self.revision
        )
        validate(candidate, ctx.config)
        return candidate


@router.put("/ai")
def configure_ai(request: Request, body: AISettingsBody, principal: Admin) -> dict[str, bool]:
    ctx: AppContext = request.app.state.context
    settings = body.resolve(request, ctx)
    save_settings(ctx.db, ctx.config, settings, principal.signature)
    ctx.logger.info(
        "Configuración de IA actualizada por %s (%s)", principal.signature, settings.provider
    )
    return {"ok": True}


@router.post("/check-ai")
def check_ai(request: Request, _: Admin, body: AISettingsBody | None = None) -> dict[str, bool]:
    ctx: AppContext = request.app.state.context
    settings = body.resolve(request, ctx) if body else ctx.ai_settings
    if settings.provider == "mock":
        raise HTTPException(409, "El proveedor de IA está en modo simulado")
    try:
        create_ai_provider(ctx.config, settings).ping()
    except ExtractionError as error:
        raise HTTPException(503, error.message) from error
    except Exception as error:
        raise HTTPException(
            503, "No se pudo verificar el proveedor y modelo configurados"
        ) from error
    return {"ok": True}


@router.post("/check-ai/extraction")
def check_extraction(
    request: Request, principal: Admin, revision: Annotated[int, Query(ge=0)]
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.context
    settings = ctx.ai_settings
    if settings.revision != revision:
        raise LockedError("La configuración cambió. Actualiza el panel antes de probar.")
    ctx.logger.info(
        "Prueba de extracción solicitada por %s (%s)", principal.signature, settings.provider
    )
    try:
        return verify_extraction(ctx.config, settings)
    except ExtractionError as error:
        raise HTTPException(502, error.message) from error
    except UserError:
        raise
    except Exception as error:
        raise HTTPException(503, "No se pudo verificar la extracción de prueba") from error
