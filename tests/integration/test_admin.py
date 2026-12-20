"""Administración web, aislamiento de empresas y revocación de sesiones."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from invoicebot.api.app import create_app
from invoicebot.application.companies import add_company
from invoicebot.application.processing import scan_invoices
from invoicebot.application.users import add_user
from invoicebot.context import AppContext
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
        assert 'href="/admin"' in client.get("/").text
        assert client.get("/admin").headers["cache-control"] == "no-store"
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
