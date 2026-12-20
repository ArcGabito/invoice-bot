"""Administración de la instalación. Solo sesiones de administrador sin límite de empresa."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError

from invoicebot.api.security import Principal, principal_dependency
from invoicebot.application import insights
from invoicebot.application.users import add_user
from invoicebot.context import AppContext
from invoicebot.domain import access
from invoicebot.errors import UserError

router = APIRouter(prefix="/api/v1/admin", tags=["administración"])


def require_admin(principal: Annotated[Principal, Depends(principal_dependency)]) -> Principal:
    if not principal.can(access.ADMIN) or principal.company_ids is not None:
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
    model = {"ollama": config.ollama.model, "anthropic": config.anthropic.model}
    return {
        "queue": config.queue.backend,
        "queue_ok": queue_ok,
        "provider": config.ai_provider,
        "model": model.get(config.ai_provider),
        "sunat": config.sunat.enabled,
        "mail": config.mail.provider,
        "sso": config.oidc.enabled,
        "jobs": ctx.job_repository.counts(),
    }


@router.post("/check-ai")
def check_ai(request: Request, _: Admin) -> dict[str, bool]:
    ctx: AppContext = request.app.state.context
    if ctx.config.ai_provider == "mock":
        raise HTTPException(409, "El proveedor de IA está en modo simulado")
    try:
        ctx.ai_provider.ping()
    except Exception as error:
        raise HTTPException(
            503, "No se pudo verificar el proveedor y modelo configurados"
        ) from error
    return {"ok": True}
