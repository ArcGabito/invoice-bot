import json
from types import SimpleNamespace

import httpx
import pytest

from invoicebot.config import load_config
from invoicebot.errors import ExtractionError, UserError
from invoicebot.infrastructure.ai.chat_provider import ChatProvider
from invoicebot.infrastructure.ai.factory import create_ai_provider
from invoicebot.infrastructure.ai.ollama_provider import OllamaProvider
from invoicebot.infrastructure.ai.schema import empty_extraction
from invoicebot.infrastructure.ai.settings import AISettings, defaults, normalize_endpoint, validate

BASE = "https://facturas.services.ai.azure.com/openai/v1"


def test_default_ollama():
    assert create_ai_provider(load_config({})).name == "ollama"


def test_compatible_endpoint_from_environment(monkeypatch):
    config = load_config(
        {
            "INVOICEBOT_AI_PROVIDER": "compatible",
            "INVOICEBOT_COMPATIBLE_ENDPOINT": "https://Gateway.example/v1/chat/completions/",
            "INVOICEBOT_COMPATIBLE_MODEL": "model",
            "INVOICEBOT_COMPATIBLE_REASONING_EFFORT": "none",
        }
    )
    active = defaults(config)
    assert active.endpoint == "https://gateway.example/v1"
    validate(active, config)

    def post(url, **kwargs):
        assert url == "https://gateway.example/v1/chat/completions"
        assert kwargs["json"]["reasoning_effort"] == "none"
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    monkeypatch.setattr(httpx, "post", post)
    assert create_ai_provider(config).ping()
    with pytest.raises(UserError):
        normalize_endpoint("compatible", "https://gateway.example/other", config)


def test_azure_extraction():
    config = load_config(
        {
            "INVOICEBOT_AI_PROVIDER": "azure",
            "INVOICEBOT_AZURE_ENDPOINT": BASE + "/chat/completions",
            "INVOICEBOT_AZURE_MODEL": "deployment",
            "INVOICEBOT_AZURE_API_KEY": "secret",
        }
    )
    active = defaults(config)
    assert active.endpoint == BASE

    def handler(request):
        assert str(request.url) == BASE + "/chat/completions"
        assert request.headers["api-key"] == "secret" and "authorization" not in request.headers
        data = json.loads(request.content)
        assert "reasoning_effort" not in data
        assert data["model"] == "deployment"
        schema = data["response_format"]["json_schema"]
        assert schema["strict"] and schema["schema"]["additionalProperties"] is False
        assert "document" in data["messages"][1]["content"]
        content = json.dumps(empty_extraction() | {"is_invoice": True, "total": "151.50"})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 2, "completion_tokens": 8},
            },
        )

    ai = ChatProvider(active, client=httpx.Client(transport=httpx.MockTransport(handler)))
    result = ai.extract(text="documento", file_name="a.pdf")
    assert result.data["total"] == "151.50" and result.usage.output_tokens == 8


def test_managed_identity_and_compatible(monkeypatch):
    class Identity:
        def __init__(self, client_id):
            assert client_id == "id"

        def get_token(self, scope):
            assert scope == "https://cognitiveservices.azure.com/.default"
            return SimpleNamespace(token="test")

    monkeypatch.setattr(
        "invoicebot.infrastructure.ai.chat_provider.ManagedIdentityCredential", Identity
    )

    def handler(request):
        assert (
            request.headers["Authorization"] == "Bearer test" and "api-key" not in request.headers
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    for settings in [
        AISettings("azure", BASE, "deployment", "managed_identity"),
        AISettings("compatible", "https://ai.example/v1", "model", "api_key", "test"),
    ]:
        assert ChatProvider(settings, client_id="id", client=client).ping()


def test_ollama_bearer():
    def handler(request):
        assert request.headers["Authorization"] == "Bearer test"
        return httpx.Response(200, json={"models": [{"name": "qwen"}]})

    ai = OllamaProvider(
        url="https://ollama.test",
        model="qwen",
        api_key="test",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert ai.ping()


@pytest.mark.parametrize(
    ("status", "kind", "retry"),
    [
        (401, "provider_auth", False),
        (429, "transient", True),
        (302, "provider_request", False),
        (200, "invalid_output", True),
    ],
)
def test_provider_errors(status, kind, retry):
    def handler(request):
        return httpx.Response(
            status, json={"choices": [{"message": {"content": "invalid"}}], "error": "SECRET"}
        )

    ai = ChatProvider(
        AISettings("azure", BASE, "model", "api_key", "SECRET"),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(ExtractionError) as exc:
        ai.extract(text="x", file_name="x.pdf")
    assert (
        "SECRET" not in str(exc.value) and exc.value.kind == kind and exc.value.retryable == retry
    )


@pytest.mark.parametrize(
    ("provider", "url"),
    [
        ("azure", "http://demo.openai.azure.com"),
        ("azure", "https://demo.openai.azure.com.example.com"),
        ("azure", "https://user@demo.openai.azure.com"),
        ("azure", BASE + "?key=1"),
        ("compatible", "http://169.254.169.254"),
        ("ollama", "http://127.0.0.1:8888"),
    ],
)
def test_invalid_endpoint(provider, url):
    with pytest.raises(UserError):
        normalize_endpoint(provider, url, load_config({}))


def test_private_endpoint():
    config = load_config({"INVOICEBOT_AI_ALLOWED_ORIGINS": "https://gateway:8443"})
    validate(
        AISettings("compatible", "https://gateway:8443/v1", "model", "api_key", "test"), config
    )
    with pytest.raises(UserError):
        validate(AISettings("ollama", "http://ollama:11434", "model", "api_key", "test"), config)
