"""Intégration Ollama locale pour l'analyse de logs en streaming."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator

import requests

logger = logging.getLogger(__name__)


class AIAnalysisError(Exception):
    """Erreur métier contenant un message sûr à afficher côté client."""


def build_log_analysis_prompt(logs_text: str, max_chars: int = 4000) -> str:
    """Construit le prompt d'analyse système pour Ollama."""
    snippet = logs_text[-max_chars:]
    return (
        "En tant qu'expert administrateur système Linux, analyse les logs suivants.\n"
        "1. Fournis un diagnostic clair et concis du problème principal.\n"
        "2. Propose une ou plusieurs commandes de réparation dans des blocs de code Markdown.\n\n"
        "Logs à analyser :\n"
        "---\n"
        f"{snippet}\n"
        "---\n"
    )


def stream_log_analysis(
    logs_text: str,
    *,
    api_url: str,
    model: str,
    timeout: int = 300,
) -> Iterator[str]:
    """Envoie les logs à Ollama et renvoie un itérateur de fragments de texte."""
    payload = {
        "model": model,
        "prompt": build_log_analysis_prompt(logs_text),
        "stream": True,
    }

    try:
        with requests.post(api_url, json=payload, stream=True, timeout=timeout) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    continue
                content = chunk.get("response", "")
                if content:
                    yield content
    except requests.exceptions.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        logger.warning("Erreur HTTP Ollama (status=%s) : %s", status_code, exc)
        if status_code == 404:
            raise AIAnalysisError(
                f"Le modèle IA '{model}' n'est pas installé sur le serveur. "
                f"Lancez la commande : `ollama pull {model}`"
            ) from exc
        raise AIAnalysisError(
            f"Le serveur Ollama a renvoyé une erreur HTTP ({status_code or 'inconnue'})."
        ) from exc
    except requests.exceptions.ConnectionError as exc:
        logger.warning("Connexion refusée vers Ollama (%s) : %s", api_url, exc)
        raise AIAnalysisError(
            "Connexion refusée. Le serveur Ollama est-il bien en cours d'exécution ?"
        ) from exc
    except requests.exceptions.Timeout as exc:
        logger.warning("Timeout lors de l'analyse Ollama (%ss).", timeout)
        raise AIAnalysisError(
            "Délai d'attente dépassé lors de la réponse d'Ollama. Réessayez plus tard."
        ) from exc
    except requests.RequestException as exc:
        logger.exception("Erreur réseau inattendue lors de l'appel Ollama.")
        raise AIAnalysisError("Erreur de communication avec le serveur Ollama.") from exc


def preload_model(*, api_url: str, model: str, timeout: int = 300) -> bool:
    """Précharge un modèle Ollama en mémoire en arrière-plan."""
    logger.info("Préchauffage du modèle IA (%s) en arrière-plan...", model)
    try:
        with requests.post(
            api_url,
            json={"model": model, "prompt": " ", "stream": False},
            timeout=timeout,
        ) as response:
            response.raise_for_status()
        logger.info("Modèle IA (%s) chargé et prêt.", model)
        return True
    except requests.RequestException as exc:
        logger.warning("Impossible de précharger le modèle IA (%s) : %s", model, exc)
        return False
