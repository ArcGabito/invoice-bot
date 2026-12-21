"""Cliente de lectura del RCE. Manual SIRE Compras v29, servicios 5.1, 5.31, 5.32 y 5.34."""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

from invoicebot.config import Config
from invoicebot.errors import UserError

SCOPE = "https://api-sire.sunat.gob.pe"
BOOKS = SCOPE + "/v1/contribuyente/migeigv/libros/"
MASS = BOOKS + "rvierce/gestionprocesosmasivos/web/masivo/"
LIMIT = 200 * 1024 * 1024


def _json(response: httpx.Response) -> dict[str, Any]:
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise UserError("Respuesta inesperada del SIRE")
    return data


def download(
    config: Config,
    ruc: str,
    period: str,
    *,
    ticket: str | None = None,
    attempts: int = 30,
    transport: httpx.BaseTransport | None = None,
) -> tuple[str, bytes]:
    """Solicita el TXT comprimido y espera su ticket. No acepta ni presenta la propuesta."""
    if config.secret("INVOICEBOT_SIRE_RUC") != ruc or not re.fullmatch("[0-9]{11}", ruc):
        raise UserError("El RUC no coincide con las credenciales de SIRE")
    if not re.fullmatch(r"[0-9]{4}(?:0[1-9]|1[0-2])", period):
        raise UserError("Periodo RCE incorrecto")
    if ticket is not None and not re.fullmatch("[0-9]{12,14}", ticket):
        raise UserError("Ticket SIRE incorrecto")

    def secret(key: str) -> str:
        value = config.secret("INVOICEBOT_SIRE_" + key)
        if not value:
            raise UserError("Falta INVOICEBOT_SIRE_" + key)
        return value

    client_id = secret("CLIENT_ID")
    if not re.fullmatch("[A-Za-z0-9_-]+", client_id):
        raise UserError("Identificador de aplicación SIRE incorrecto")
    try:
        with httpx.Client(timeout=45, transport=transport, follow_redirects=False) as client:
            auth = _json(
                client.post(
                    f"https://api-seguridad.sunat.gob.pe/v1/clientessol/{client_id}/oauth2/token/",
                    data={
                        "grant_type": "password",
                        "scope": SCOPE,
                        "client_id": client_id,
                        "client_secret": secret("CLIENT_SECRET"),
                        "username": ruc + secret("USER"),
                        "password": secret("PASSWORD"),
                    },
                )
            )
            token = auth.get("access_token")
            if not isinstance(token, str) or not token:
                raise UserError("SUNAT no devolvió un token SIRE")
            client.headers.update(
                {
                    "Authorization": "Bearer " + token,
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                }
            )
            if not ticket:
                request = _json(
                    client.get(
                        BOOKS
                        + f"rce/propuesta/web/propuesta/{period}/exportacioncomprobantepropuesta",
                        params={"codTipoArchivo": 0, "codOrigenEnvio": 2},
                    )
                )
                ticket = str(request.get("numTicket", ""))
                if not re.fullmatch("[0-9]{12,14}", ticket):
                    raise UserError("SUNAT no devolvió un ticket de propuesta válido")
            for attempt in range(attempts):
                if attempt:
                    time.sleep(5)
                result = _json(
                    client.get(
                        MASS + "consultaestadotickets",
                        params={
                            "perIni": period,
                            "perFin": period,
                            "page": 1,
                            "perPage": 20,
                            "codLibro": "080000",
                            "codOrigenEnvio": 2,
                            "numTicket": ticket,
                        },
                    )
                )
                for report in result.get("registros", []):
                    detail = report.get("detalleTicket") or {}
                    if str(report.get("numTicket") or detail.get("numTicket")) != ticket:
                        continue
                    if (
                        str(report.get("perTributario")) != period
                        or str(report.get("codLibro", "080000")) != "080000"
                    ):
                        raise UserError("El ticket pertenece a otro periodo o libro")
                    status = str(report.get("desEstadoProceso", "")).casefold()
                    if any(
                        word in status for word in ("rechazado", "error", "fallido", "cancelado")
                    ):
                        raise UserError(f"SUNAT rechazó el ticket {ticket}")
                    files = report.get("archivoReporte") or []
                    if not files or status.strip() != "terminado":
                        continue
                    if len(files) != 1:
                        raise UserError("El ticket tiene varias partes. Revisa la descarga en SIRE")
                    file = files[0]
                    kind = file.get("codTipoArchivoReporte", file.get("codTipoAchivoReporte"))
                    params = {
                        "nomArchivoReporte": file["nomArchivoReporte"],
                        "codTipoArchivoReporte": "null" if kind is None else str(kind),
                        "perTributario": period,
                        "codProceso": report["codProceso"],
                        "numTicket": ticket,
                        "codLibro": "080000",
                    }
                    with client.stream(
                        "GET", MASS + "archivoreporte", params=params, headers={"Accept": "*/*"}
                    ) as response:
                        response.raise_for_status()
                        data = bytearray()
                        for chunk in response.iter_bytes():
                            if len(data) + len(chunk) > LIMIT:
                                raise UserError("La descarga SIRE supera 200 MB")
                            data.extend(chunk)
                        if not data.startswith(b"PK\x03\x04"):
                            raise UserError("SIRE no devolvió el ZIP de la propuesta")
                        return ticket, bytes(data)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        suffix = f" Reanuda con --ticket {ticket}." if ticket and ticket.isdigit() else ""
        code = (
            f" HTTP {exc.response.status_code}." if isinstance(exc, httpx.HTTPStatusError) else ""
        )
        raise UserError("No se pudo descargar la propuesta del SIRE." + code + suffix) from None
    raise UserError(f"El ticket aún no está listo. Reanuda con --ticket {ticket}")
