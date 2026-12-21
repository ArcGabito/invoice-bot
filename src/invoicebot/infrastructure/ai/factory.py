"""Selección de proveedor según la configuración efectiva del trabajo."""

from invoicebot.application.ports import AiProvider
from invoicebot.config import Config
from invoicebot.infrastructure.ai.settings import AISettings, defaults, validate


def create_ai_provider(config: Config, settings: AISettings | None = None) -> AiProvider:
    active = settings or defaults(config)
    if active.provider == "mock":
        from invoicebot.infrastructure.ai.mock_provider import MockProvider

        return MockProvider()

    validate(active, config)
    if active.provider == "ollama":
        from invoicebot.infrastructure.ai.ollama_provider import OllamaProvider

        o = config.ollama
        return OllamaProvider(
            url=active.endpoint,
            model=active.model,
            api_key=active.api_key,
            think=o.think,
            num_ctx=o.num_ctx,
            timeout_s=o.timeout_s,
        )

    from invoicebot.infrastructure.ai.chat_provider import ChatProvider

    return ChatProvider(
        active,
        client_id=config.secret("AZURE_CLIENT_ID"),
        reasoning_effort=config.env.get("INVOICEBOT_COMPATIBLE_REASONING_EFFORT"),
    )
