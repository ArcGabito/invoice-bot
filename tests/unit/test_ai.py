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
            assert scope == "https://ai.azure.com/.default"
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


def test_verify_ai_identity_cli(monkeypatch):
    from typer.testing import CliRunner

    from invoicebot import cli

    monkeypatch.setenv("INVOICEBOT_AZURE_ENDPOINT", BASE)
    monkeypatch.setenv("INVOICEBOT_AZURE_MODEL", "deployment")
    monkeypatch.setenv("AZURE_CLIENT_ID", "drill-client")
    calls = []

    class Identity:
        def __init__(self, client_id):
            assert client_id == "drill-client"

        def get_token(self, scope):
            assert scope == "https://ai.azure.com/.default"
            return SimpleNamespace(token="private-token")

    def post(url, **kwargs):
        assert url == BASE + "/chat/completions"
        assert kwargs["headers"] == {"Authorization": "Bearer private-token"}
        assert kwargs["json"]["response_format"]["type"] == "json_schema"
        assert "F001-00000777" in kwargs["json"]["messages"][1]["content"]
        calls.append(url)
        data = empty_extraction() | {
            "is_invoice": True,
            "supplier_ruc": "20100047218",
            "customer_ruc": "20601234565",
            "number": "777",
            "series": "F001",
            "currency": "PEN",
            "igv": "36.00",
            "total": "236.00",
            "supplier_name": "private-response",
        }
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(data)}}]})

    monkeypatch.setattr(
        "invoicebot.infrastructure.ai.chat_provider.ManagedIdentityCredential", Identity
    )
    monkeypatch.setattr(httpx, "post", post)
    runner = CliRunner()
    args = ["--json", "--provider", "azure", "verify-ai", "--require-azure-identity"]
    monkeypatch.setenv("INVOICEBOT_AZURE_API_KEY", "private-key")
    refused = runner.invoke(cli.app, args)
    assert refused.exit_code == 2 and "private-key" not in refused.output and not calls
    monkeypatch.setenv("INVOICEBOT_AZURE_API_KEY", "")
    result = runner.invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert len(calls) == 1 and len(report["fields"]) == 8 and report["auth"] == "managed_identity"
    assert "private-" not in result.output


def test_verify_ai_wrong_values_and_failure(monkeypatch):
    from invoicebot.application.verify_ai import verify_extraction
    from invoicebot.infrastructure.ai.mock_provider import MockProvider

    config = load_config({})
    active = defaults(config)
    with pytest.raises(UserError):
        verify_extraction(config, active, require_azure_identity=True)
    with pytest.raises(UserError):
        verify_extraction(config, AISettings("mock", "", "test", "none"))

    def extract(self, **kwargs):
        result = MockProvider().extract(**kwargs)
        result.data["igv"] = "37.00"
        return result

    monkeypatch.setattr(OllamaProvider, "extract", extract)
    with pytest.raises(ExtractionError, match="IGV"):
        verify_extraction(config, active)

    def invalid(self, **kwargs):
        raise ExtractionError("secret", kind="provider_auth", raw_response="secret")

    monkeypatch.setattr(OllamaProvider, "extract", invalid)
    with pytest.raises(ExtractionError, match="permisos") as exc:
        verify_extraction(config, active)
    assert "secret" not in str(exc.value) and exc.value.raw_response is None
