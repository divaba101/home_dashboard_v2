"""Tests de rendu des templates, assets vendored hors-ligne et absence de CDN/XSS."""

from __future__ import annotations

import re
from pathlib import Path

from tests.conftest import TEST_PASSWORD


def test_all_authenticated_pages_render_without_external_cdns(make_app):
    app = make_app(WTF_CSRF_ENABLED=True)
    client = app.test_client()

    login_html = client.get("/login").get_data(as_text=True)
    assert "Home Dashboard" in login_html
    assert 'name="csrf_token"' in login_html
    token = re.search(r'name="csrf_token"\s+value="([^"]+)"', login_html).group(1)
    assert client.post("/login", data={"password": TEST_PASSWORD, "csrf_token": token}).status_code == 302

    pages = ["/", "/explorer", "/logs", "/terminal", "/domotique"]
    asset_paths: set[str] = set()

    for page in pages:
        resp = client.get(page)
        assert resp.status_code == 200, f"Échec de rendu pour {page}"
        html = resp.get_data(as_text=True)

        # Aucun CDN externe
        assert "cdnjs.cloudflare.com" not in html
        assert "cdn.jsdelivr.net" not in html

        # Tous les formulaires POST contiennent un jeton CSRF
        for form in re.findall(r"<form\b[^>]*method=[\"']post[\"'][^>]*>.*?</form>", html, re.I | re.S):
            assert 'name="csrf_token"' in form, f"Formulaire POST sans CSRF sur {page}"

        for match in re.findall(r'["\'](/static/[^"\']+)["\']', html):
            asset_paths.add(match)

    # Chaque asset statique référencé existe et répond 200
    assert any("socket.io.min.js" in p for p in asset_paths)
    assert any("chart.umd.min.js" in p for p in asset_paths)
    assert any("xterm.js" in p for p in asset_paths)
    assert any("xterm.css" in p for p in asset_paths)
    assert any("marked.min.js" in p for p in asset_paths)
    assert any("purify.min.js" in p for p in asset_paths)
    for asset in sorted(asset_paths):
        resp = client.get(asset)
        assert resp.status_code == 200, f"Asset manquant : {asset}"
        resp.close()


def test_templates_avoid_unsafe_innerhtml_and_xterm_css_is_in_head(auth_client):
    index_html = auth_client.get("/").get_data(as_text=True)
    domotique_html = auth_client.get("/domotique").get_data(as_text=True)
    logs_html = auth_client.get("/logs").get_data(as_text=True)
    terminal_html = auth_client.get("/terminal").get_data(as_text=True)

    assert ".innerHTML" not in index_html
    assert ".innerHTML" not in domotique_html
    assert "DOMPurify.sanitize" in logs_html
    assert "innerHTML +=" not in logs_html

    head_section = terminal_html.split("</head>", 1)[0]
    body_section = terminal_html.split("</head>", 1)[1]
    assert "xterm.css" in head_section
    assert "xterm.css" not in body_section


def test_no_personal_domain_or_hardcoded_user_path_left_in_repo():
    repo_root = Path(__file__).resolve().parent.parent
    forbidden = ("fellous-dalayrac.freeboxos.fr", "/media/jack/casaos-data")
    for path in repo_root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_root).as_posix()
        if rel.startswith((".git/", ".venv/", "static/vendor/", "tests/")):
            continue
        content = path.read_text(encoding="utf-8", errors="ignore")
        for needle in forbidden:
            assert needle not in content, f"{needle!r} trouvé dans {rel}"
