"""Fixtures pytest partagées pour Home Dashboard."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app_v2 import create_app
from services.monitor_v2 import clear_services_cache

TEST_SECRET = "test-secret-key-0123456789abcdef0123456789abcdef"
TEST_PASSWORD = "VeryStrongTestPassword!2026"


def extract_csrf_token(html: str) -> str:
    """Extrait le jeton CSRF depuis un input hidden ou une balise meta."""
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        match = re.search(r'name="csrf-token"\s+content="([^"]+)"', html)
    assert match, "Jeton CSRF introuvable dans la réponse HTML."
    return match.group(1)


@pytest.fixture()
def workspace_dirs(tmp_path: Path) -> dict[str, Path]:
    """Crée des répertoires isolés (y compris dossiers frères pour tester les préfixes)."""
    explorer_root = tmp_path / "explorer"
    explorer_sibling = tmp_path / "explorer-secret"
    log_dir = tmp_path / "logs"
    log_sibling = tmp_path / "logs-secret"
    outside = tmp_path / "outside"

    for directory in (explorer_root, explorer_sibling, log_dir, log_sibling, outside):
        directory.mkdir()

    (explorer_root / "hello.txt").write_text("bonjour monde", encoding="utf-8")
    (explorer_root / ".hidden").write_text("secret cache", encoding="utf-8")
    sub = explorer_root / "subdir"
    sub.mkdir()
    (sub / "nested.txt").write_text("contenu imbrique", encoding="utf-8")

    (explorer_sibling / "leak.txt").write_text("NE PAS LIRE", encoding="utf-8")
    (outside / "secret.txt").write_text("HORS RACINE", encoding="utf-8")

    (log_dir / "app.log").write_text(
        "".join(f"line {i}\n" for i in range(1, 251)), encoding="utf-8"
    )
    (log_sibling / "private.log").write_text("TOP SECRET LOG\n", encoding="utf-8")

    return {
        "root": tmp_path,
        "explorer_root": explorer_root,
        "explorer_sibling": explorer_sibling,
        "subdir": sub,
        "log_dir": log_dir,
        "log_sibling": log_sibling,
        "outside": outside,
    }


@pytest.fixture()
def make_app(workspace_dirs: dict[str, Path]):
    """Fabrique une instance Flask isolée par test."""
    created_apps = []

    def _factory(**overrides):
        clear_services_cache()
        cfg = {
            "TESTING": True,
            "SECRET_KEY": TEST_SECRET,
            "ADMIN_PASSWORD": TEST_PASSWORD,
            "EXPLORER_ROOT": str(workspace_dirs["explorer_root"]),
            "ALLOWED_LOG_DIRS": [str(workspace_dirs["log_dir"])],
            "RATELIMIT_STORAGE_URI": "memory://",
            "RATELIMIT_ENABLED": False,
            "WTF_CSRF_ENABLED": False,
            "SERVICES_CACHE_TTL": 0.0,
            "DISABLE_BACKGROUND_TASKS": True,
        }
        cfg.update(overrides)
        app = create_app(config_override=cfg, environ={}, load_env_file=False)
        created_apps.append(app)
        return app

    yield _factory

    for app in created_apps:
        app.extensions["terminal_manager"].close_all()
        app.extensions["bg_state"]["stop_event"].set()


@pytest.fixture()
def app(make_app):
    return make_app()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def auth_client(app):
    client = app.test_client()
    resp = client.post("/login", data={"password": TEST_PASSWORD})
    assert resp.status_code == 302
    return client
