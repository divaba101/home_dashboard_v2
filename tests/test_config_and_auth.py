"""Tests de configuration, secrets, authentification, CSRF, rate-limit et en-têtes."""

from __future__ import annotations

import pytest

from app_v2 import create_app
from config_v2 import build_config, parse_external_port_mapping
from tests.conftest import TEST_PASSWORD, TEST_SECRET, extract_csrf_token


def test_build_config_rejects_missing_or_default_secrets():
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        build_config(environ={}, load_env_file=False)

    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        build_config(
            environ={"SECRET_KEY": "Dev_Secret_Key_Change_Me", "ADMIN_PASSWORD": TEST_PASSWORD},
            load_env_file=False,
        )

    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        build_config(
            environ={"SECRET_KEY": TEST_SECRET, "ADMIN_PASSWORD": "admin"},
            load_env_file=False,
        )

    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        build_config(
            environ={"SECRET_KEY": TEST_SECRET, "ADMIN_PASSWORD": "MonSuperMotDePasse"},
            load_env_file=False,
        )


def test_build_config_insecure_dev_mode_generates_random_ephemeral_secret():
    cfg1 = build_config(environ={"ALLOW_INSECURE_DEFAULTS": "1"}, load_env_file=False)
    cfg2 = build_config(environ={"ALLOW_INSECURE_DEFAULTS": "1"}, load_env_file=False)
    assert cfg1["SECRET_KEY"] != "Dev_Secret_Key_Change_Me"
    assert cfg1["SECRET_KEY"] != cfg2["SECRET_KEY"]
    assert len(cfg1["SECRET_KEY"]) >= 64


def test_plaintext_admin_password_is_not_stored_in_app_config(app):
    assert "ADMIN_PWD" not in app.config
    assert "ADMIN_PASSWORD" not in app.config
    assert TEST_PASSWORD not in str(app.config["USERS"]["admin"])


def test_external_port_mapping_defaults_empty_and_validates_json():
    cfg = build_config(
        environ={"SECRET_KEY": TEST_SECRET, "ADMIN_PASSWORD": TEST_PASSWORD},
        load_env_file=False,
    )
    assert cfg["EXTERNAL_PORT_MAPPING"] == {}

    valid = parse_external_port_mapping(
        '{"8000": {"host": "dash.example.com", "port": 18000, "scheme": "https"}, '
        '"bad": {"host": "x", "port": 1}, '
        '"9000": {"host": "evil.com/path", "port": 9000}, '
        '"9001": {"host": "ok.example.com", "port": 99999}}'
    )
    assert valid == {8000: {"host": "dash.example.com", "port": 18000, "scheme": "https"}}
    assert parse_external_port_mapping("{not-json") == {}


def test_cookie_and_security_headers(app, client):
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"

    resp = client.get("/login")
    assert resp.status_code == 200
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "same-origin"


def test_protected_routes_require_login_and_removed_routes_are_404(client):
    protected = [
        "/",
        "/explorer",
        "/download?path=hello.txt",
        "/logs",
        "/terminal",
        "/domotique",
        "/api/services",
        "/api/domotique/scan",
        "/api/domotique/ha_devices",
    ]
    for path in protected:
        resp = client.get(path)
        assert resp.status_code == 302, f"{path} devrait rediriger vers /login"
        assert "/login" in resp.headers["Location"]

    # Anciennes routes supprimées / dupliquées
    assert client.get("/api/monitor/scan").status_code == 404
    assert client.post("/api/domotique/toggle", json={"id": "1"}).status_code == 404
    assert client.get("/explorer_redirect").status_code == 404


def test_login_logout_post_only_and_safe_next_redirect(client):
    # Mauvais mot de passe
    bad = client.post("/login", data={"password": "wrong"})
    assert bad.status_code == 200
    assert "Mot de passe incorrect" in bad.get_data(as_text=True)

    # Open redirect bloqué
    resp = client.post("/login?next=https://evil.example/phish", data={"password": TEST_PASSWORD})
    assert resp.status_code == 302
    assert resp.headers["Location"] == "/"

    # GET /logout interdit (protection CSRF de déconnexion)
    assert client.get("/logout").status_code == 405

    # POST /logout réussit
    out = client.post("/logout")
    assert out.status_code == 302
    assert "/login" in out.headers["Location"]

    # Double slash bloqué
    resp2 = client.post("/login?next=//evil.example", data={"password": TEST_PASSWORD})
    assert resp2.headers["Location"] == "/"
    client.post("/logout")

    # Redirection locale valide autorisée
    resp3 = client.post("/login?next=/logs", data={"password": TEST_PASSWORD})
    assert resp3.headers["Location"] == "/logs"


def test_csrf_protection_enforced_when_enabled(make_app):
    app = make_app(WTF_CSRF_ENABLED=True)
    client = app.test_client()

    # POST sans jeton CSRF -> 400
    no_token = client.post("/login", data={"password": TEST_PASSWORD})
    assert no_token.status_code == 400

    # Récupération du jeton sur GET /login puis connexion valide
    page = client.get("/login").get_data(as_text=True)
    token = extract_csrf_token(page)
    ok = client.post("/login", data={"password": TEST_PASSWORD, "csrf_token": token})
    assert ok.status_code == 302
    assert ok.headers["Location"] == "/"

    # POST /logout sans jeton CSRF -> 400
    assert client.post("/logout").status_code == 400

    dash = client.get("/").get_data(as_text=True)
    token2 = extract_csrf_token(dash)
    assert client.post("/logout", data={"csrf_token": token2}).status_code == 302


def test_login_rate_limit_applies_to_post_only(make_app):
    app = make_app(RATELIMIT_ENABLED=True)
    client = app.test_client()

    # Rafraîchir GET /login plus de 5 fois ne doit PAS déclencher 429
    for _ in range(8):
        assert client.get("/login").status_code == 200

    # 5 tentatives POST autorisées, la 6e est limitée (429)
    for _ in range(5):
        resp = client.post("/login", data={"password": "bad"})
        assert resp.status_code == 200

    blocked = client.post("/login", data={"password": "bad"})
    assert blocked.status_code == 429


def test_trust_proxy_enables_proxy_fix():
    app = create_app(
        config_override={
            "TESTING": True,
            "SECRET_KEY": TEST_SECRET,
            "ADMIN_PASSWORD": TEST_PASSWORD,
            "TRUST_PROXY": True,
            "DISABLE_BACKGROUND_TASKS": True,
        },
        environ={},
        load_env_file=False,
    )
    assert app.wsgi_app.__class__.__name__ == "ProxyFix"
