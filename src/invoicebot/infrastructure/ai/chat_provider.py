"""Chat Completions v1 para Azure AI Foundry y servicios compatibles."""

from __future__ import annotations

from typing import Any

import httpx
from azure.identity import ManagedIdentityCredential
from pydantic import ValidationError

from invoicebot.application.ports import AiExtractionResult, AiUsage
from invoicebot.errors import ExtractionError
from invoicebot.infrastructure.ai.prompt import SYSTEM_PROMPT, build_user_prompt
from invoicebot.infrastructure.ai.schema import Extraction
from invoicebot.infrastructure.ai.settings import AISettings


class ChatProvider:
    def __init__(
        self,
        settings: AISettings,
        *,
        client_id: str | None = None,
        reasoning_effort: str | None = None,
        client: httpx.Client | None = None,
    ):
        self.name = settings.provider
        self.model = settings.model
        self.settings = settings
        self.client = client
        self.reasoning_effort = reasoning_effort
        self.credential = (
            ManagedIdentityCredential(client_id=client_id)
            if settings.auth == "managed_identity"
            else None
        )

    def _headers(self) -> dict[str, str]:
        if self.credential:
            try:
                token = self.credential.get_token("https://ai.azure.com/.default")
            except Exception as error:
                raise ExtractionError(
                    "No se pudo autenticar la identidad administrada en Azure", kind="provider_auth"
                ) from error
            return {"Authorization": f"Bearer {token.token}"}
        if self.settings.api_key:
            if self.name == "azure":
                return {"api-key": self.settings.api_key}
            return {"Authorization": f"Bearer {self.settings.api_key}"}
        return {}

    def _request(
        self,
        messages: list[dict[str, str]],
        *,
        probe: bool = False,
        schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"model": self.model, "messages": messages}
        if self.name == "compatible" and self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        if not probe:
            name = "invoice" if schema is None else "account"
            schema = schema or Extraction.model_json_schema()
            schema["additionalProperties"] = False
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": schema},
            }
        try:
            post = self.client.post if self.client else httpx.post
            response = post(
                self.settings.endpoint + "/chat/completions",
                json=body,
                headers=self._headers(),
                timeout=20.0 if probe else 120.0,
                follow_redirects=False,
            )
        except httpx.TimeoutException as error:
            raise ExtractionError(
                "El servicio de IA superó el tiempo de espera", kind="transient", retryable=True
            ) from error
        except httpx.HTTPError as error:
            raise ExtractionError(
                "No se pudo contactar con el servicio de IA", kind="transient", retryable=True
            ) from error
        if not response.is_success:
            status = response.status_code
            retryable = status in (408, 429) or status >= 500
            kind = (
                "transient"
                if retryable
                else "provider_auth"
                if status in (401, 403)
                else "provider_request"
            )
            raise ExtractionError(
                f"El servicio de IA respondió HTTP {status}. Revisa el acceso, el modelo y el soporte de JSON Schema.",
                kind=kind,
                retryable=retryable,
            )
        try:
            data = response.json()
            choice = data["choices"][0]
            if choice.get("finish_reason") == "content_filter" or choice["message"].get("refusal"):
                raise ExtractionError("El modelo rechazó la solicitud", kind="refused")
            if (
                not isinstance(choice["message"]["content"], str)
                or not choice["message"]["content"].strip()
            ):
                raise ValueError
        except (AttributeError, ValueError, IndexError, KeyError, TypeError) as error:
            raise ExtractionError(
                "Respuesta de IA incompleta", kind="invalid_output", retryable=True
            ) from error
        return data

    def structured(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> str:
        return self._request(messages, schema=schema)["choices"][0]["message"]["content"]

    def extract(self, *, text: str, file_name: str, ocr: bool = False) -> AiExtractionResult:
        result = self._request(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": build_user_prompt(text=text, file_name=file_name, ocr=ocr),
                },
            ]
        )
        content = result["choices"][0]["message"]["content"]
        try:
            extraction = Extraction.model_validate_json(content)
        except ValidationError as error:
            raise ExtractionError(
                "La respuesta de IA no cumple el esquema del comprobante",
                kind="invalid_output",
                retryable=True,
                raw_response=content,
            ) from error
        usage = result.get("usage") or {}
        return AiExtractionResult(
            extraction.model_dump(),
            content,
            result.get("model") or self.model,
            AiUsage(usage.get("prompt_tokens"), usage.get("completion_tokens")),
        )

    def ping(self) -> str:
        self._request([{"role": "user", "content": "Responde únicamente OK."}], probe=True)
        return f"Modelo {self.model} disponible"
