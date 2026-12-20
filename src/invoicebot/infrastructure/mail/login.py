"""Inicio de sesión del usuario en el buzón (`invoicebot mail login`).

- Google Workspace usa una cuenta de servicio o un token de actualización.
- Microsoft: flujo de código de dispositivo (microsoft.com/devicelogin).

El acceso se guarda en data/mail-token.json: protégelo como una contraseña.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from invoicebot.infrastructure.mail.base import MailError
from invoicebot.infrastructure.mail.oauth import request_token
from invoicebot.infrastructure.mail.sources import (
    GRAPH_DELEGATED_SCOPE,
    MICROSOFT_LOGIN_URL,
)

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"


def microsoft_device_login(
    *,
    client_id: str,
    tenant: str,
    login_url: str = MICROSOFT_LOGIN_URL,
    scope: str = GRAPH_DELEGATED_SCOPE,
    say: Callable[[str], None],
    client: httpx.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    base = f"{login_url}/{tenant}/oauth2/v2.0"
    http = client or httpx.Client(timeout=30)
    try:
        res = http.post(f"{base}/devicecode", data={"client_id": client_id, "scope": scope})
        device = res.json()
    except (httpx.HTTPError, ValueError) as error:
        raise MailError(f"No se pudo contactar a Microsoft: {error}") from error
    if not device.get("device_code") or not device.get("user_code"):
        detail = (device.get("error_description") or "").split("\r\n")[
            0
        ] or f"HTTP {res.status_code}"
        raise MailError(
            f"Microsoft rechazó el inicio de sesión: {detail}. Revisa INVOICEBOT_MAIL_MS_CLIENT_ID, "
            'INVOICEBOT_MAIL_MS_TENANT y que la aplicación permita "flujos de cliente público".',
            auth=True,
        )
    say(
        f"Abre {device.get('verification_uri', 'https://microsoft.com/devicelogin')} en un navegador, "
        f"escribe el código {device['user_code']} e inicia sesión con la cuenta de correo."
    )
    interval = float(device.get("interval") or 5)
    deadline = time.monotonic() + float(device.get("expires_in") or 900)
    while time.monotonic() < deadline:
        sleep(interval)
        status, body = request_token(
            f"{base}/token",
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "client_id": client_id,
                "device_code": device["device_code"],
            },
            client=http,
        )
        if body.get("refresh_token"):
            return str(body["refresh_token"])
        if body.get("error") == "authorization_pending":
            continue
        if body.get("error") == "slow_down":
            interval += 5
            continue
        detail = (
            (body.get("error_description") or "").split("\r\n")[0]
            or body.get("error")
            or f"HTTP {status}"
        )
        raise MailError(f"No se completó el inicio de sesión: {detail}", auth=True)
    raise MailError("El código venció sin que se iniciara sesión", auth=True)


# --- Almacén del acceso ------------------------------------------------------------


def read_mail_token(path: str) -> dict[str, Any] | None:
    try:
        token = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return token if isinstance(token, dict) and token.get("refreshToken") else None


def write_mail_token(
    path: str, *, provider: str, client_id: str, account: str, refresh_token: str
) -> None:
    """Escritura atómica con permisos solo para el propietario."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "provider": provider,
        "clientId": client_id,
        "account": account,
        "refreshToken": refresh_token,
        "savedAt": datetime.now(UTC).isoformat(),
    }
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".mail-token-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
