"""Blueprint Domotique : page web, scan réseau nmap et intégration Home Assistant."""

from __future__ import annotations

import logging

import nmap
import requests
from flask import Blueprint, current_app, jsonify, render_template
from flask_login import login_required

from services.extensions import limiter

logger = logging.getLogger(__name__)
domotique_bp = Blueprint("domotique", __name__)

ALLOWED_HA_DOMAINS = frozenset(
    {"light", "switch", "sensor", "climate", "media_player", "cover"}
)


@domotique_bp.route("/domotique")
@login_required
def domotique_page():
    """Affiche la page de découverte des appareils domotiques."""
    return render_template("domotique_v2.html")


@domotique_bp.route("/api/domotique/scan")
@login_required
@limiter.limit("10 per minute")
def scan_domotique():
    """Scanne le sous-réseau local (ping scan nmap -sn) et retourne du JSON."""
    subnet = current_app.config.get("LOCAL_SUBNET", "192.168.1.0/24")
    try:
        scanner = nmap.PortScanner()
        scan_result = scanner.scan(hosts=subnet, arguments="-sn")
    except nmap.PortScannerError as exc:
        logger.warning("nmap indisponible ou en erreur : %s", exc)
        return (
            jsonify(
                {
                    "error": (
                        "L'outil système 'nmap' est introuvable ou a échoué. "
                        "Installez-le sur le serveur (ex. sudo apt install nmap)."
                    )
                }
            ),
            503,
        )
    except Exception:
        logger.exception("Erreur inattendue lors du scan réseau domotique.")
        return jsonify({"error": "Erreur interne lors du scan réseau."}), 500

    hosts = []
    for ip, data in scan_result.get("scan", {}).items():
        hostnames = data.get("hostnames") or []
        hostname = (
            hostnames[0].get("name", "")
            if hostnames and isinstance(hostnames[0], dict)
            else ""
        )
        state = data.get("status", {}).get("state", "")
        hosts.append({"ip": ip, "hostname": hostname, "state": state})

    return jsonify({"devices": hosts, "count": len(hosts)}), 200


@domotique_bp.route("/api/domotique/ha_devices")
@login_required
def ha_devices():
    """Récupère les entités Home Assistant via son API REST locale.

    Configurez ``HA_URL`` et ``HA_TOKEN`` dans votre fichier ``.env``.
    """
    ha_url = str(current_app.config.get("HA_URL", "")).strip().rstrip("/")
    ha_token = str(current_app.config.get("HA_TOKEN", "")).strip()

    if not ha_url or not ha_token:
        return (
            jsonify(
                {
                    "error": (
                        "Home Assistant n'est pas configuré. "
                        "Renseignez HA_URL et HA_TOKEN dans votre fichier .env."
                    )
                }
            ),
            400,
        )

    headers = {
        "Authorization": f"Bearer {ha_token}",
        "Content-Type": "application/json",
    }
    try:
        resp = requests.get(f"{ha_url}/api/states", headers=headers, timeout=5)
    except requests.exceptions.Timeout:
        logger.warning("Timeout lors de l'appel à Home Assistant (%s).", ha_url)
        return jsonify({"error": "Délai d'attente dépassé lors du contact Home Assistant."}), 504
    except requests.RequestException as exc:
        logger.warning("Erreur de connexion à Home Assistant (%s) : %s", ha_url, exc)
        return jsonify({"error": "Impossible de contacter Home Assistant."}), 502

    if resp.status_code == 401:
        return (
            jsonify(
                {
                    "error": (
                        "Authentification Home Assistant invalide (401). "
                        "Vérifiez HA_TOKEN dans votre fichier .env."
                    )
                }
            ),
            401,
        )

    if resp.status_code != 200:
        logger.warning("Réponse HTTP inattendue de Home Assistant : %s", resp.status_code)
        return jsonify({"error": f"Erreur Home Assistant (HTTP {resp.status_code})."}), 502

    try:
        entities = resp.json()
    except ValueError:
        logger.warning("Réponse JSON invalide reçue de Home Assistant.")
        return jsonify({"error": "Réponse invalide reçue de Home Assistant."}), 502

    if not isinstance(entities, list):
        return jsonify({"error": "Format de réponse Home Assistant inattendu."}), 502

    filtered = [
        entity
        for entity in entities
        if isinstance(entity, dict)
        and isinstance(entity.get("entity_id"), str)
        and entity["entity_id"].split(".", 1)[0] in ALLOWED_HA_DOMAINS
    ]
    return jsonify({"devices": filtered, "count": len(filtered)}), 200
