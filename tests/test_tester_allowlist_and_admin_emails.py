"""Private tester allowlist (ALLOWED_TESTER_EMAILS) and ADMIN_EMAILS admin privileges."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.core import hosting
from app.core.config import normalize_database_url, settings
from app.main import app

TESTERS = "balavenkateshm140@gmail.com,sivasanthoshsagar@gmail.com"
PASSWORD = "TesterPass123!"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"


def _register(client, email, role=None):
    body = {"email": email, "password": PASSWORD, "full_name": "Test User"}
    if role:
        body["role"] = role
    return client.post("/api/v1/auth/register", json=body)


def _login(client, email):
    return client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})


def _me(client, token):
    return client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})


# ----- ALLOWED_TESTER_EMAILS -------------------------------------------------------
def test_empty_tester_list_keeps_signup_and_login_open(client, monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_TESTER_EMAILS", "")
    email = _email("open")
    assert _register(client, email).status_code == 200
    assert _login(client, email).status_code == 200


def test_tester_list_allows_listed_emails_case_insensitively(client, monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_TESTER_EMAILS", "")
    listed = _email("listed")
    assert _register(client, listed).status_code == 200
    monkeypatch.setattr(settings, "ALLOWED_TESTER_EMAILS", f" {listed.upper()} , {TESTERS}")
    assert _login(client, listed).status_code == 200


def test_tester_list_allows_signup_for_listed_email(client, monkeypatch):
    email = _email("newtester")
    monkeypatch.setattr(settings, "ALLOWED_TESTER_EMAILS", f"{TESTERS},{email.upper()}")
    assert _register(client, email).status_code == 200
    assert _login(client, email).status_code == 200


def test_tester_list_blocks_unlisted_signup_and_login(client, monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_TESTER_EMAILS", "")
    outsider = _email("outsider")
    assert _register(client, outsider).status_code == 200

    monkeypatch.setattr(settings, "ALLOWED_TESTER_EMAILS", TESTERS)
    blocked_signup = _register(client, _email("stranger"))
    assert blocked_signup.status_code == 403
    assert blocked_signup.json()["detail"] == "Access is currently restricted to approved testers."

    blocked_login = _login(client, outsider)
    assert blocked_login.status_code == 403
    assert blocked_login.json()["detail"] == "Access is currently restricted to approved testers."


def test_tester_helpers(monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_TESTER_EMAILS", "")
    assert hosting.tester_email_allowed("anyone@example.com")
    monkeypatch.setattr(settings, "ALLOWED_TESTER_EMAILS", TESTERS)
    assert hosting.tester_email_allowed(" BalaVenkatEshm140@gmail.com ")
    assert hosting.tester_email_allowed("sivasanthoshsagar@gmail.com")
    assert not hosting.tester_email_allowed("other@example.com")


# ----- ADMIN_EMAILS ----------------------------------------------------------------
def test_admin_email_gets_admin_role_and_can_upload_templates(client, monkeypatch):
    admin = _email("admin")
    other = _email("designer")
    monkeypatch.setattr(settings, "ADMIN_EMAILS", admin.upper())

    reg_admin = _register(client, admin)
    assert reg_admin.status_code == 200, reg_admin.text
    assert reg_admin.json()["role"] == "ADMIN"

    reg_other = _register(client, other)
    assert reg_other.status_code == 200, reg_other.text
    assert reg_other.json()["role"] != "ADMIN"

    login_admin = _login(client, admin)
    assert login_admin.status_code == 200
    token_admin = login_admin.json()["access_token"]
    assert _me(client, token_admin).json()["role"] == "ADMIN"

    token_other = _login(client, other).json()["access_token"]
    assert _me(client, token_other).json()["role"] != "ADMIN"

    # Admin template upload endpoint: admin passes the role gate (422 = missing form fields),
    # non-admin is refused with 403.
    admin_call = client.get("/api/v1/admin/template-sets/", headers={"Authorization": f"Bearer {token_admin}"})
    assert admin_call.status_code == 200, admin_call.text
    other_call = client.get("/api/v1/admin/template-sets/", headers={"Authorization": f"Bearer {token_other}"})
    assert other_call.status_code == 403
    upload_other = client.post("/api/v1/admin/template-sets/", headers={"Authorization": f"Bearer {token_other}"})
    assert upload_other.status_code == 403
    upload_admin = client.post("/api/v1/admin/template-sets/", headers={"Authorization": f"Bearer {token_admin}"})
    assert upload_admin.status_code != 403 and upload_admin.status_code != 401


def test_existing_account_in_admin_emails_is_promoted_on_login(client, monkeypatch):
    email = _email("later-admin")
    monkeypatch.setattr(settings, "ADMIN_EMAILS", "")
    assert _register(client, email).json()["role"] != "ADMIN"
    monkeypatch.setattr(settings, "ADMIN_EMAILS", email)
    token = _login(client, email).json()["access_token"]
    assert _me(client, token).json()["role"] == "ADMIN"
    assert client.get("/api/v1/admin/template-sets/", headers={"Authorization": f"Bearer {token}"}).status_code == 200


# ----- DATABASE_URL normalization --------------------------------------------------
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("postgres://u:p@host:5432/db", "postgresql+asyncpg://u:p@host:5432/db"),
        ("postgresql://u:p@host:5432/db", "postgresql+asyncpg://u:p@host:5432/db"),
        ("postgresql+psycopg2://u:p@host/db", "postgresql+asyncpg://u:p@host/db"),
        ("postgresql+asyncpg://u:p@host/db", "postgresql+asyncpg://u:p@host/db"),
        ("postgresql://u:p@host/db?sslmode=require", "postgresql+asyncpg://u:p@host/db?ssl=require"),
    ],
)
def test_database_url_normalization(raw, expected):
    assert normalize_database_url(raw) == expected
