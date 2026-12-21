"""Administración web, aislamiento de empresas y revocación de sesiones."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from invoicebot.api.app import create_app
from invoicebot.application.companies import add_company
from invoicebot.application.processing import scan_invoices
from invoicebot.application.users import add_user, bootstrap_admin
from invoicebot.config import load_config
from invoicebot.context import AppContext
from invoicebot.errors import UserError
from tests import builders

pytestmark = pytest.mark.db
URL = "https://invoicebot.test"
USERS = "/api/v1/admin/users"
PASSWORD = "solo-pruebas-2026"


def login(client, name, password=PASSWORD):
    res = client.post("/api/v1/auth/login", json={"username": name, "password": password})
    assert res.status_code == 200
    return {"x-csrf-token": res.json()["csrf"]}


def test_admin_access(config, clean_db):
    ctx = AppContext(config)
    company = add_company(ctx.companies, ruc="20601234565", name="Demo")
    for name, role, ids in (("auditor", "auditor", None), ("limited", "admin", [company["id"]])):
        add_user(ctx.users, name, role=role, company_ids=ids, password=PASSWORD)
    with TestClient(create_app(ctx), base_url=URL) as client:
        assert client.get("/admin", follow_redirects=False).status_code == 303
        assert client.get(USERS).status_code == 401
        for name in ("auditor", "limited"):
            headers = login(client, name)
            assert client.get("/admin").status_code == 403
            assert client.get(USERS).status_code == 403
            assert client.get("/api/v1/admin/services").status_code == 403
            assert client.post("/api/v1/admin/check-ai", headers=headers).status_code == 403
            assert 'href="/admin"' not in client.get("/").text
            client.post("/api/v1/auth/logout", headers=headers)


def test_manage_users(config, clean_db):
    ctx = AppContext(config)
    admin = add_user(ctx.users, "admin", password=PASSWORD)
    company = add_company(ctx.companies, ruc="20601234565", name="Demo")
    with TestClient(create_app(ctx), base_url=URL) as client:
        headers = login(client, "admin")
        review = client.get("/")
        assert 'href="/admin"' in review.text
        panel = client.get("/admin")
        assert panel.headers["cache-control"] == "no-store"
        for page in (panel, review, client.get("/login")):
            assert 'href="/static/theme.css"' in page.text
        assert client.get("/static/theme.css").status_code == 200
        assert client.get("/static/fonts/inter-latin.woff2").content.startswith(b"wOF2")
        assert client.get("/static/admin.js").status_code == 200
        body = dict(
            username="ana", display_name="Ana", role="accountant", company_ids=[company["id"]]
        )
        assert client.post(USERS, json=body).status_code == 403
        for invalid in (
            {"company_ids": []},
            {"company_ids": [-1]},
            {"role": "admin"},
            {"role": "x"},
        ):
            assert client.post(USERS, headers=headers, json=body | invalid).status_code == 400
        result = client.post(USERS, headers=headers, json=body)
        assert result.status_code == 201
        assert result.headers["cache-control"] == "no-store"
        credentials = result.json()
        res = client.get(USERS)
        assert "password" not in res.text and credentials["password"] not in res.text
        ana = next(u for u in res.json()["items"] if u["username"] == "ana")
        assert ana["company_ids"] == [company["id"]] and not ana["all_companies"]
        access = {"active": False, "role": "auditor", "company_ids": None}
        own_url = f"{USERS}/{admin.user['id']}/access"
        assert client.put(own_url, headers=headers, json=access).status_code == 409
        with TestClient(create_app(ctx), base_url=URL) as other:
            login(other, "ana", credentials["password"])
            assert other.get("/api/v1/auth/me").json()["all_companies"] is False
            assert (
                client.put(f"{USERS}/{ana['id']}/access", headers=headers, json=access).status_code
                == 200
            )
            assert other.get("/api/v1/auth/me").status_code == 401
            assert other.post("/api/v1/auth/login", json=credentials).status_code == 401


def test_dashboard_filters(config, clean_db, tmp_path):
    ctx = AppContext(config)
    add_user(ctx.users, "admin", password=PASSWORD)
    a = add_company(ctx.companies, ruc="20601234565", name="Demo")
    b = add_company(ctx.companies, ruc="20100070970", name="Otra")
    builders.write(tmp_path / "inbox" / "a.xml", builders.ubl_invoice())
    scan_invoices(ctx.deps, root=str(tmp_path / "inbox"))
    month = datetime.now(UTC).strftime("%Y-%m")
    url = f"/api/v1/admin/overview?month={month}"
    with TestClient(create_app(ctx), base_url=URL) as client:
        headers = login(client, "admin")
        data = client.get(url + f"&company_id={a['id']}").json()
        assert sum(row["received"] for row in data["daily"]) == data["received"] == 1
        assert data["review"] == {"pending": 1}
        assert client.get(url + f"&company_id={b['id']}").json()["received"] == 0
        assert client.get("/api/v1/admin/overview?month=2026-13").status_code == 422
        services = client.get("/api/v1/admin/services").json()
        assert services["provider"] == "mock" and services["queue_ok"]
        assert client.post("/api/v1/admin/check-ai", headers=headers).status_code == 409


def test_setup_https_and_one_time(config, clean_db):
    url = "/api/v1/auth/setup"
    body = dict(username="first", password=PASSWORD, token="a" * 64)
    with TestClient(create_app(AppContext(config)), base_url=URL) as client:
        assert client.get("/setup").status_code == 404
        assert client.post(url, json=body).status_code == 404
    ctx = AppContext(load_config(dict(config.env, INVOICEBOT_BOOTSTRAP_TOKEN=body["token"])))
    with TestClient(create_app(ctx), base_url=URL) as client:
        assert client.get("http://invoicebot.test/setup").status_code == 403
        assert client.post("http://invoicebot.test" + url, json=body).status_code == 403
        page = client.get("/admin")
        assert page.url.path == "/setup" and body["token"] not in page.text
        assert page.headers["cache-control"] == "no-store"
        invalid = client.post(url, json=body | {"password": "short"})
        assert (
            invalid.status_code == 422
            and "short" not in invalid.text
            and body["token"] not in invalid.text
        )
        assert client.post(url, json=body | {"token": "incorrecto"}).status_code == 403
        assert not ctx.users.has_users()
        assert client.post(url, json=body).status_code == 201
        login(client, "first")
        assert client.get("/admin").status_code == 200
        ctx.users.set_active(ctx.users.list_users()[0]["id"], False)
        assert client.get("/setup").status_code == 404
        assert client.post(url, json=body | {"username": "second"}).status_code == 404


def test_bootstrap_concurrent_replicas(users):
    barrier = Barrier(2)

    def attempt(username):
        barrier.wait(timeout=5)
        try:
            bootstrap_admin(users, username, PASSWORD)
        except UserError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sum(workers.map(attempt, ["admin1", "admin2"])) == 1
    assert len(users.list_users()) == 1


def test_schedule_admin(config, clean_db):
    ctx = AppContext(config)
    add_user(ctx.users, "admin", password=PASSWORD)
    add_user(ctx.users, "reader", role="auditor", password=PASSWORD)
    repo = ctx.job_repository
    original = [
        {
            "name": "retry",
            "task": "documents.retry",
            "cron": "*/10 * * * *",
            "payload": {"limit": 10},
        }
    ]
    repo.sync_schedules(original)
    url = "/api/v1/admin/schedules/retry"
    body = {"cron": "0 8 * * 1-5", "enabled": False}
    with TestClient(create_app(ctx), base_url=URL) as client:
        other = login(client, "reader")
        assert client.put(url, json=body, headers=other).status_code == 403
        headers = login(client, "admin")
        assert client.put(url, json=body).status_code == 403
        assert client.put(url + "missing", json=body, headers=headers).status_code == 404
        assert (
            client.put(url, json=body | {"cron": "0 0 31 2 *"}, headers=headers).status_code == 400
        )
        assert (
            client.put(url, json=body | {"task": "db.backup"}, headers=headers).status_code == 422
        )
        assert client.put(url, json=body, headers=headers).status_code == 200
        repo.sync_schedules(original)
        row = repo.get_schedule("retry")
        assert not row["enabled"] and row["cron"] == body["cron"] and row["next_run_at"] is None
        assert row["payload"] == {"limit": 10} and row["task"] == "documents.retry"
        assert client.put(url, json=body | {"enabled": True}, headers=headers).status_code == 200
        assert repo.get_schedule("retry")["next_run_at"] is not None


def test_password_reset(config, clean_db):
    ctx = AppContext(config)
    admin = add_user(ctx.users, "admin", password=PASSWORD)
    user = add_user(ctx.users, "lector", password=PASSWORD, role="auditor")
    path = f"{USERS}/{user.user['id']}/reset-password"
    with (
        TestClient(create_app(ctx), base_url=URL) as client,
        TestClient(create_app(ctx), base_url=URL) as other,
    ):
        headers = login(client, "admin")
        login(other, "lector")
        assert client.post(path).status_code == 403
        assert (
            client.post(f"{USERS}/{admin.user['id']}/reset-password", headers=headers).status_code
            == 409
        )
        result = client.post(path, headers=headers)
        assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
        assert other.get("/api/v1/auth/me").status_code == 401
        login(other, "lector", result.json()["password"])


def test_manage_ai_across_replicas(config, clean_db, monkeypatch):
    from sqlalchemy import text

    ctx = AppContext(config)
    worker = AppContext(config)
    add_user(ctx.users, "admin", password=PASSWORD)
    add_user(ctx.users, "auditor", role="auditor", password=PASSWORD)
    secret = "key-only-for-test"
    endpoint = "https://demo.openai.azure.com"
    body = {
        "provider": "azure",
        "endpoint": endpoint,
        "model": "deployment",
        "auth": "api_key",
        "api_key": secret,
        "revision": 0,
    }
    path = "/api/v1/admin/ai"
    probe = "/api/v1/admin/check-ai"
    assert worker.worker_deps.ai_provider.name == "mock"
    with TestClient(create_app(ctx), base_url=URL) as client:
        headers = login(client, "auditor")
        assert client.put(path, json=body, headers=headers).status_code == 403
        headers = login(client, "admin")
        assert client.put(path, json=body).status_code == 403
        invalid = client.put(path, json=body | {"model": ""}, headers=headers)
        assert invalid.status_code == 422 and secret not in invalid.text
        assert (
            client.put(
                path, json=body | {"endpoint": "http://internal"}, headers=headers
            ).status_code
            == 400
        )
        monkeypatch.setattr(
            "invoicebot.infrastructure.ai.chat_provider.ChatProvider.ping", lambda self: self.model
        )
        assert client.post(probe, json=body, headers=headers).status_code == 200
        assert worker.ai_provider.name == "mock"
        assert client.put(path, json=body, headers=headers).status_code == 200
        res = client.get("/api/v1/admin/services")
        assert secret not in res.text and res.json()["ai"]["has_key"]
        assert worker.worker_deps.ai_provider.name == "azure"
        assert worker.ai_settings.api_key == secret
        with clean_db.begin() as conn:
            stored = conn.execute(text("SELECT encrypted_key FROM ai_settings")).scalar_one()
            assert stored and secret not in stored
        assert client.put(path, json=body, headers=headers).status_code == 409
        body.update(revision=1, api_key=None, model="other")
        changed = body | {"endpoint": "https://different.openai.azure.com"}
        assert client.put(path, json=changed, headers=headers).status_code == 400
        assert client.post(probe, json=changed, headers=headers).status_code == 400
        assert client.put(path, json=body, headers=headers).status_code == 200
        assert worker.ai_settings.api_key == secret and worker.ai_settings.model == "other"
        body.update(revision=2, provider="ollama", endpoint="http://ollama:11434", auth="none")
        assert client.put(path, json=body, headers=headers).status_code == 200
        assert worker.worker_deps.ai_provider.name == "ollama" and not worker.ai_settings.api_key
        with clean_db.begin() as conn:
            assert conn.execute(text("SELECT encrypted_key FROM ai_settings")).scalar_one() is None
    worker.close()


def test_check_extraction_only_admin_without_writes(config, clean_db, monkeypatch):
    from invoicebot.infrastructure.ai.settings import AISettings, save_settings

    ctx = AppContext(config)
    add_user(ctx.users, "admin", password=PASSWORD)
    add_user(ctx.users, "auditor", role="auditor", password=PASSWORD)
    settings = AISettings(
        "azure", "https://demo.openai.azure.com/openai/v1", "test", "managed_identity"
    )
    save_settings(clean_db, config, settings, "admin")
    calls = []

    def verify(config, active):
        calls.append(active)
        return {"ok": True, "auth": active.auth}

    monkeypatch.setattr("invoicebot.api.admin.verify_extraction", verify)
    path = "/api/v1/admin/check-ai/extraction?revision="
    with TestClient(create_app(ctx), base_url=URL) as client:
        headers = login(client, "auditor")
        assert client.post(path + "1", headers=headers).status_code == 403
        headers = login(client, "admin")
        assert client.post(path + "1").status_code == 403
        assert client.post(path + "0", headers=headers).status_code == 409
        assert not calls
        res = client.post(path + "1", headers=headers)
        assert res.status_code == 200 and res.json()["auth"] == "managed_identity"
        assert calls == [ctx.ai_settings] and ctx.ai_settings.revision == 1
        assert ctx.repository.search_invoices()[1] == 0
