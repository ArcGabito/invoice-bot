"""Configuración global de inferencia. SQL comparte cambios entre réplicas y workers."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import text

from invoicebot.config import Config
from invoicebot.errors import ConfigError, LockedError, UserError
from invoicebot.infrastructure.db.connection import Database

_AZURE = re.compile(r"[a-z0-9][a-z0-9-]*\.(?:services\.ai|openai)\.azure\.com")
_AUTH = {
    "ollama": ("none", "api_key"),
    "azure": ("managed_identity", "api_key"),
    "compatible": ("none", "api_key"),
}


@dataclass(frozen=True)
class AISettings:
    provider: str
    endpoint: str
    model: str
    auth: str
    api_key: str | None = field(default=None, repr=False)
    revision: int = 0

    def public(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "endpoint": self.endpoint,
            "model": self.model,
            "auth": self.auth,
            "has_key": bool(self.api_key),
            "revision": self.revision,
        }


def normalize_endpoint(provider: str, endpoint: str, config: Config) -> str:
    url = endpoint.strip().rstrip("/")
    if not re.fullmatch(r"https?://[a-zA-Z0-9._:-]+(?:/[a-zA-Z0-9._/-]*)?", url):
        raise UserError("Indica una URL base HTTP o HTTPS sin parámetros ni credenciales")
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError as error:
        raise UserError("Puerto de inferencia no válido") from error
    host = (parts.hostname or "").lower()
    if not host or parts.netloc.endswith(":") or port == 0 or ".." in parts.path:
        raise UserError("Endpoint de inferencia no válido")
    origin = f"{parts.scheme}://{parts.netloc.lower()}"
    path = parts.path.removesuffix("/chat/completions") if provider != "ollama" else parts.path
    if provider == "azure":
        if parts.scheme != "https" or not _AZURE.fullmatch(host) or port not in (443, None):
            raise UserError("Usa el endpoint HTTPS de tu recurso de Azure AI Foundry")
        if path not in ("", "/openai/v1"):
            raise UserError(
                "El endpoint de Foundry debe terminar en /openai/v1 o en el dominio del recurso"
            )
        return origin + "/openai/v1"

    # No permitir que un formulario web haga peticiones arbitrarias a la red del servidor.
    base = (
        config.ollama.url
        if provider == "ollama"
        else config.env.get("INVOICEBOT_COMPATIBLE_ENDPOINT", "")
    )
    trusted = {
        item.strip().lower().rstrip("/")
        for item in config.env.get("INVOICEBOT_AI_ALLOWED_ORIGINS", "").split(",")
    }
    trusted.add("http://ollama:11434" if provider == "ollama" else "https://api.openai.com")
    # El destino configurado debe seguir siendo válido al releer la URL normalizada de SQL.
    base_url = base.strip().rstrip("/")
    if provider == "compatible":
        base_url = base_url.removesuffix("/chat/completions")
    base_url = re.sub(r"^https?://[^/]+", lambda match: match[0].lower(), base_url)
    if origin not in trusted and origin + path != base_url:
        raise UserError(
            "Origen no autorizado. Añádelo a INVOICEBOT_AI_ALLOWED_ORIGINS en el despliegue."
        )
    return origin + path


def defaults(config: Config) -> AISettings:
    provider = config.ai_provider
    if provider == "mock":
        return AISettings("mock", "", "regex-heuristics-v1", "none")
    prefix = f"INVOICEBOT_{provider.upper()}_"
    key = config.secret(prefix + "API_KEY")
    auth = "api_key" if key else _AUTH[provider][0]
    endpoint = (
        config.ollama.url if provider == "ollama" else config.env.get(prefix + "ENDPOINT", "")
    )
    model = config.ollama.model if provider == "ollama" else config.env.get(prefix + "MODEL", "")
    if endpoint:
        endpoint = normalize_endpoint(provider, endpoint, config)
    return AISettings(provider, endpoint, model, auth, key)


def _cipher(config: Config, *, create: bool) -> Fernet:
    """La clave maestra se inyecta o vive en el volumen compartido, fuera de SQL."""
    configured = config.secret("INVOICEBOT_AI_SETTINGS_KEY")
    try:
        if configured:
            return Fernet(configured.encode("ascii"))
        path = Path(config.data_dir) / ".ai-settings.key"
        if create:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "wb") as new_file:
                    new_file.write(Fernet.generate_key())
        return Fernet(path.read_bytes().strip())
    except (OSError, ValueError) as error:
        raise ConfigError(
            "Revisa la clave INVOICEBOT_AI_SETTINGS_KEY o el volumen de datos compartido"
        ) from error


def read_settings(db: Database, config: Config) -> AISettings:
    with db.begin() as conn:
        row = conn.execute(text("SELECT * FROM ai_settings WHERE id=1")).mappings().first()
    if row is None:
        return defaults(config)
    key = None
    if row["encrypted_key"]:
        try:
            payload = json.loads(
                _cipher(config, create=False).decrypt(row["encrypted_key"].encode())
            )
        except InvalidToken as error:
            raise ConfigError(
                "No se pudo descifrar la clave de IA. Revisa la clave maestra."
            ) from error
        if payload[:2] != [row["provider"], row["endpoint"]]:
            raise ConfigError("La credencial de IA no corresponde al destino configurado")
        key = payload[2]
    return AISettings(
        row["provider"], row["endpoint"], row["model"], row["auth"], key, row["revision"]
    )


def validate(settings: AISettings, config: Config) -> None:
    if settings.provider not in _AUTH or settings.auth not in _AUTH[settings.provider]:
        raise UserError("Autenticación no admitida para este proveedor")
    if not settings.model.strip() or not settings.model.isprintable():
        raise UserError("Indica el nombre del modelo o despliegue")
    if normalize_endpoint(settings.provider, settings.endpoint, config) != settings.endpoint:
        raise UserError("Revisa la URL base del servicio")
    if settings.auth == "api_key":
        if not settings.api_key or not re.fullmatch(r"[!-~]{1,4096}", settings.api_key):
            raise UserError("Introduce la API key para este endpoint")
        if not settings.endpoint.startswith("https://"):
            raise UserError("El uso de una API key requiere un endpoint HTTPS")


def save_settings(db: Database, config: Config, settings: AISettings, actor: str) -> None:
    validate(settings, config)
    with db.begin() as conn:
        revision = conn.execute(
            text("SELECT revision FROM ai_settings WITH (UPDLOCK,HOLDLOCK) WHERE id=1")
        ).scalar()
        if (revision or 0) != settings.revision:
            raise LockedError("La configuración cambió. Actualiza el panel antes de guardar.")
        encrypted = None
        if settings.auth == "api_key":
            payload = json.dumps([settings.provider, settings.endpoint, settings.api_key]).encode()
            encrypted = _cipher(config, create=True).encrypt(payload).decode()
        params = {
            "provider": settings.provider,
            "endpoint": settings.endpoint,
            "model": settings.model,
            "auth": settings.auth,
            "key": encrypted,
            "actor": actor,
        }
        if revision is None:
            conn.execute(
                text("""INSERT INTO ai_settings
               (id,revision,provider,endpoint,model,auth,encrypted_key,updated_by)
               VALUES (1,1,:provider,:endpoint,:model,:auth,:key,:actor)"""),
                params,
            )
        else:
            conn.execute(
                text("""UPDATE ai_settings SET revision=revision+1,provider=:provider,
            endpoint=:endpoint,model=:model,auth=:auth,encrypted_key=:key,updated_by=:actor,
            updated_at=SYSUTCDATETIME() WHERE id=1"""),
                params,
            )
