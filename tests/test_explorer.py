"""Tests de l'explorateur de fichiers, téléchargement et upload sécurisé."""

from __future__ import annotations

import io
import os
from pathlib import Path


def test_single_upload_route_registered(app):
    upload_rules = [rule for rule in app.url_map.iter_rules() if rule.rule == "/upload"]
    assert len(upload_rules) == 1
    assert upload_rules[0].endpoint == "explorer.upload"


def test_explorer_lists_files_hides_dotfiles_and_skips_broken_symlinks(auth_client, workspace_dirs):
    root: Path = workspace_dirs["explorer_root"]
    # Lien symbolique cassé + lien pointant hors racine
    os.symlink(root / "does-not-exist.txt", root / "broken_link")
    os.symlink(workspace_dirs["outside"] / "secret.txt", root / "escape_link")

    resp = auth_client.get("/explorer")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "hello.txt" in html
    assert "subdir" in html
    assert "13 o" in html  # taille de "bonjour monde"
    assert ".hidden" not in html
    assert "broken_link" not in html
    assert "escape_link" not in html
    assert "ignoré(s)" in html


def test_explorer_missing_root_does_not_fallback_to_cwd(make_app, tmp_path: Path):
    missing = tmp_path / "does_not_exist"
    app = make_app(EXPLORER_ROOT=str(missing))
    client = app.test_client()
    client.post("/login", data={"password": "VeryStrongTestPassword!2026"})

    resp = client.get("/explorer")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "app_v2.py" not in html
    assert "introuvable" in html
    assert 'id="file-upload"' not in html


def test_explorer_blocks_sibling_prefix_and_file_path(auth_client, workspace_dirs):
    sibling = workspace_dirs["explorer_sibling"]
    resp = auth_client.get(f"/explorer?path={sibling}")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "leak.txt" not in html
    assert "hors de la racine" in html

    # Passer un fichier au lieu d'un dossier ne doit pas planter
    file_path = workspace_dirs["explorer_root"] / "hello.txt"
    resp2 = auth_client.get(f"/explorer?path={file_path}")
    assert resp2.status_code == 200
    assert "pas un répertoire" in resp2.get_data(as_text=True)


def test_download_blocks_sibling_prefix_traversal_and_symlinks(auth_client, workspace_dirs):
    root: Path = workspace_dirs["explorer_root"]
    sibling_file = workspace_dirs["explorer_sibling"] / "leak.txt"
    escape_link = root / "symlink_outside.txt"
    os.symlink(workspace_dirs["outside"] / "secret.txt", escape_link)

    assert auth_client.get("/download").status_code == 400
    assert auth_client.get(f"/download?path={sibling_file}").status_code == 403
    assert auth_client.get(f"/download?path={root}/../outside/secret.txt").status_code == 403
    assert auth_client.get(f"/download?path={escape_link}").status_code == 403
    assert auth_client.get(f"/download?path={root}").status_code == 403
    assert auth_client.get(f"/download?path={root}/inexistant.txt").status_code == 404

    ok = auth_client.get(f"/download?path={root / 'hello.txt'}")
    assert ok.status_code == 200
    assert ok.data == b"bonjour monde"


def test_upload_to_subdirectory_and_overwrite_protection(auth_client, workspace_dirs):
    subdir: Path = workspace_dirs["subdir"]
    root: Path = workspace_dirs["explorer_root"]

    resp = auth_client.post(
        "/upload",
        data={
            "path": str(subdir),
            "file": (io.BytesIO(b"version 1"), "note.txt"),
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 302
    assert (subdir / "note.txt").read_bytes() == b"version 1"
    assert not (root / "note.txt").exists()

    # Refus d'écrasement par défaut
    resp_dup = auth_client.post(
        "/upload",
        data={
            "path": str(subdir),
            "file": (io.BytesIO(b"version 2"), "note.txt"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp_dup.status_code == 200
    assert (subdir / "note.txt").read_bytes() == b"version 1"
    assert "existe déjà" in resp_dup.get_data(as_text=True)

    # Écrasement explicite autorisé avec overwrite=1
    resp_ow = auth_client.post(
        "/upload",
        data={
            "path": str(subdir),
            "overwrite": "1",
            "file": (io.BytesIO(b"version 2"), "note.txt"),
        },
        content_type="multipart/form-data",
    )
    assert resp_ow.status_code == 302
    assert (subdir / "note.txt").read_bytes() == b"version 2"


def test_upload_security_edge_cases(auth_client, workspace_dirs):
    root: Path = workspace_dirs["explorer_root"]
    sibling: Path = workspace_dirs["explorer_sibling"]

    # Sibling prefix bloqué
    resp = auth_client.post(
        "/upload",
        data={"path": str(sibling), "file": (io.BytesIO(b"x"), "pwn.txt")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 403
    assert not (sibling / "pwn.txt").exists()

    # Dossier symlink vers l'extérieur bloqué
    dir_link = root / "link_out"
    os.symlink(workspace_dirs["outside"], dir_link)
    resp_sym = auth_client.post(
        "/upload",
        data={"path": str(dir_link), "file": (io.BytesIO(b"x"), "pwn.txt")},
        content_type="multipart/form-data",
    )
    assert resp_sym.status_code == 403
    assert not (workspace_dirs["outside"] / "pwn.txt").exists()

    # Fichier symlink vers l'extérieur impossible à écraser
    file_link = root / "target.txt"
    os.symlink(workspace_dirs["outside"] / "secret.txt", file_link)
    resp_fl = auth_client.post(
        "/upload",
        data={
            "path": str(root),
            "overwrite": "1",
            "file": (io.BytesIO(b"hack"), "target.txt"),
        },
        content_type="multipart/form-data",
    )
    assert resp_fl.status_code == 403
    assert (workspace_dirs["outside"] / "secret.txt").read_text(encoding="utf-8") == "HORS RACINE"

    # Nom de fichier vide après secure_filename ("...")
    resp_bad_name = auth_client.post(
        "/upload",
        data={"path": str(root), "file": (io.BytesIO(b"x"), "...")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp_bad_name.status_code == 200
    assert "invalide" in resp_bad_name.get_data(as_text=True)

    # Sans fichier et sans Referer (ne doit ni planter ni rediriger vers un hôte externe)
    resp_no_file = auth_client.post(
        "/upload",
        data={"path": str(root)},
        headers={"Referer": "https://evil.example/"},
    )
    assert resp_no_file.status_code == 302
    assert resp_no_file.headers["Location"].startswith("/explorer")


def test_upload_respects_max_content_length(make_app, workspace_dirs):
    app = make_app(MAX_CONTENT_LENGTH=64, MAX_UPLOAD_MB=1)
    client = app.test_client()
    client.post("/login", data={"password": "VeryStrongTestPassword!2026"})

    resp = client.post(
        "/upload",
        data={
            "path": str(workspace_dirs["explorer_root"]),
            "file": (io.BytesIO(b"A" * 1024), "big.bin"),
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 413
