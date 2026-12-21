"""Diagnóstico de inferencia con una factura fija, sin almacenar documentos ni respuestas."""

from __future__ import annotations

from time import monotonic
from typing import Any

from invoicebot.config import Config
from invoicebot.errors import ExtractionError, UserError
from invoicebot.infrastructure.ai.factory import create_ai_provider
from invoicebot.infrastructure.ai.settings import AISettings
from invoicebot.money import to_cents

_SAMPLE = """COMERCIAL ANDINA S.A.C.
RUC: 20100047218
FACTURA ELECTRONICA
F001-00000777
Fecha de emision: 15/10/2026
Senor(es): CLIENTE DEMO S.A.
RUC: 20601234565
Moneda: Soles S/ (PEN)
Op. Gravadas S/ 200.00
IGV 18% S/ 36.00
Importe Total S/ 236.00"""


def verify_extraction(
    config: Config, settings: AISettings, *, require_azure_identity: bool = False
) -> dict[str, Any]:
    """Exige el proveedor y la autenticación solicitados antes de enviar la muestra."""
    if require_azure_identity and (
        settings.provider != "azure" or settings.auth != "managed_identity" or settings.api_key
    ):
        raise UserError(
            "La prueba requiere Azure AI Foundry con identidad administrada y sin API key"
        )
    if settings.provider == "mock":
        raise UserError("La prueba de extracción requiere un proveedor real")

    provider = create_ai_provider(config, settings)
    start = monotonic()
    try:
        data = provider.extract(text=_SAMPLE, file_name="prueba-invoicebot.pdf").data
    except ExtractionError as error:
        # No exponer el cuerpo remoto, ni siquiera si el proveedor devuelve credenciales.
        message = {
            "provider_auth": "Revisa la autenticación y los permisos de inferencia",
            "provider_request": "Revisa el despliegue y el soporte de JSON Schema",
            "invalid_output": "El modelo no devolvió el esquema de una factura",
            "transient": "El servicio de IA no respondió a tiempo o no está disponible",
        }.get(error.kind, "No se pudo completar la extracción de prueba")
        raise ExtractionError(message, kind=error.kind) from None

    checks = {
        "comprobante": data["is_invoice"] is True,
        "RUC del emisor": data["supplier_ruc"] == "20100047218",
        "RUC del cliente": data["customer_ruc"] == "20601234565",
        "serie": data["series"] == "F001",
        "número": (data["number"] or "").lstrip("0") == "777",
        "moneda": data["currency"] == "PEN",
    }
    for label, key, expected in [("total", "total", 23600), ("IGV", "igv", 3600)]:
        try:
            checks[label] = to_cents(data[key]) == expected
        except ValueError:
            checks[label] = False
    errors = [field for field, passed in checks.items() if not passed]
    if errors:
        raise ExtractionError(
            "La extracción no coincide en " + ", ".join(errors), kind="invalid_output"
        )
    return {
        "ok": True,
        "provider": settings.provider,
        "model": settings.model,
        "auth": settings.auth,
        "revision": settings.revision,
        "elapsed_ms": round((monotonic() - start) * 1000),
        "fields": list(checks),
    }
