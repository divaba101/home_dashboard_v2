"""Tests de lecture bornée des logs et du moteur IA Ollama."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from services.ai_engine import AIAnalysisError, stream_log_analysis
from services.path_utils import tail_lines


def test_logs_blocks_sibling_prefix_and_symlinks_and_distinguishes_missing(
    auth_client, workspace_dirs
):
    log_dir: Path = workspace_dirs["log_dir"]
    log_sibling: Path = workspace_dirs["log_sibling"]

    # Préfixe frère -> non autorisé
    resp_sib = auth_client.post("/logs", data={"file_path": str(log_sibling / "private.log")})
    html_sib = resp_sib.get_data(as_text=True)
    assert "TOP SECRET LOG" not in html_sib
    assert "non autorisé" in html_sib

    # Symlink vers extérieur -> non autorisé
    sym = log_dir / "escape.log"
    os.symlink(workspace_dirs["outside"] / "secret.txt", sym)
    resp_sym = auth_client.post("/logs", data={"file_path": str(sym)})
    assert "HORS RACINE" not in resp_sym.get_data(as_text=True)
    assert "non autorisé" in resp_sym.get_data(as_text=True)

    # Fichier inexistant MAIS dans le répertoire autorisé -> message "introuvable"
    resp_missing = auth_client.post("/logs", data={"file_path": str(log_dir / "missing.log")})
    html_missing = resp_missing.get_data(as_text=True)
    assert "introuvable" in html_missing
    assert "non autorisé" not in html_missing

    # Lecture valide avec nombre de lignes configurable
    resp_ok = auth_client.post(
        "/logs", data={"file_path": str(log_dir / "app.log"), "lines": "50"}
    )
    html_ok = resp_ok.get_data(as_text=True)
    assert resp_ok.status_code == 200
    assert "line 250" in html_ok
    assert "line 201" in html_ok
    assert "line 200\n" not in html_ok


def test_tail_lines_reads_only_end_of_large_file(tmp_path: Path):
    big = tmp_path / "huge.log"
    with big.open("w", encoding="utf-8") as fh:
        for idx in range(1, 50_001):
            fh.write(f"2026-01-01 INFO entry number {idx:06d} payload-padding-xxxx\n")

    lines = tail_lines(str(big), max_lines=25, chunk_size=1024, max_bytes=64 * 1024)
    assert len(lines) == 25
    assert lines[0].startswith("2026-01-01 INFO entry number 049976")
    assert lines[-1].startswith("2026-01-01 INFO entry number 050000")


def test_stream_log_analysis_success_and_context_manager_closed():
    mock_resp = MagicMock()
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.iter_lines.return_value = [
        json.dumps({"response": "Bonjour "}).encode(),
        b"not-valid-json",
        b"",
        json.dumps({"response": "monde"}).encode(),
    ]

    with patch("services.ai_engine.requests.post", return_value=mock_resp) as post_mock:
        chunks = list(
            stream_log_analysis("ERR disk full", api_url="http://127.0.0.1:11434/api/generate", model="llama3")
        )

    assert chunks == ["Bonjour ", "monde"]
    assert post_mock.call_count == 1
    mock_resp.__exit__.assert_called_once()


def test_stream_log_analysis_error_handling():
    # 404 modèle absent
    resp_404 = MagicMock(status_code=404)
    err_404 = requests.exceptions.HTTPError("404", response=resp_404)
    with patch("services.ai_engine.requests.post", side_effect=err_404):
        with pytest.raises(AIAnalysisError, match="ollama pull llama3"):
            list(stream_log_analysis("log", api_url="http://localhost/api", model="llama3"))

    # HTTPError avec response=None (ne doit pas lever AttributeError)
    err_none = requests.exceptions.HTTPError("boom", response=None)
    with patch("services.ai_engine.requests.post", side_effect=err_none):
        with pytest.raises(AIAnalysisError, match="inconnue"):
            list(stream_log_analysis("log", api_url="http://localhost/api", model="llama3"))

    # Connexion refusée
    with patch(
        "services.ai_engine.requests.post",
        side_effect=requests.exceptions.ConnectionError("refused"),
    ):
        with pytest.raises(AIAnalysisError, match="Connexion refusée"):
            list(stream_log_analysis("log", api_url="http://localhost/api", model="llama3"))
