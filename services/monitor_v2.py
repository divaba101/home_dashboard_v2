"""Blueprint et utilitaires de monitoring système et détection des services actifs."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psutil
import requests
from bs4 import BeautifulSoup
from flask import Blueprint, current_app, jsonify, request
from flask_login import login_required

logger = logging.getLogger(__name__)
monitor_bp = Blueprint("monitor", __name__)

IGNORED_PORTS = frozenset({5000, 22})
MAX_TITLE_BYTES = 32 * 1024
MAX_TITLE_LENGTH = 120

_cache_lock = threading.Lock()
_services_cache: dict[tuple[bool, tuple[tuple[int, str, int, str], ...]], tuple[float, list[dict[str, Any]]]] = {}


def clear_services_cache() -> None:
    """Vide le cache mémoire des services détectés (utile pour les tests)."""
    with _cache_lock:
        _services_cache.clear()


def get_web_title(port: int) -> str | None:
    """Récupère le titre HTML ``<title>`` d'un service local avec lecture bornée."""
    url = f"http://127.0.0.1:{port}"
    try:
        with requests.get(
            url,
            timeout=(0.25, 0.3),
            stream=True,
            allow_redirects=True,
        ) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").lower()
            if content_type and "html" not in content_type and not content_type.startswith("text/"):
                return None

            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_content(chunk_size=4096):
                if not chunk:
                    break
                remaining = MAX_TITLE_BYTES - total
                chunks.append(chunk[:remaining])
                total += len(chunk)
                if total >= MAX_TITLE_BYTES:
                    break

            encoding = response.encoding or "utf-8"
            html = b"".join(chunks).decode(encoding, errors="replace")
            soup = BeautifulSoup(html, "html.parser")
            raw_title = soup.title.string if soup.title and soup.title.string else None
            if not raw_title:
                return None
            cleaned = " ".join(raw_title.split())
            return cleaned[:MAX_TITLE_LENGTH] if cleaned else None
    except requests.RequestException:
        return None
    except Exception:
        logger.debug("Impossible d'extraire le titre HTML du port %d.", port, exc_info=True)
        return None


def _mapping_key(
    mapping: Mapping[int, Mapping[str, Any]],
) -> tuple[tuple[int, str, int, str], ...]:
    return tuple(
        sorted(
            (
                int(port),
                str(entry["host"]),
                int(entry["port"]),
                str(entry.get("scheme", "http")),
            )
            for port, entry in mapping.items()
        )
    )


def scan_active_services(
    external: bool = False,
    *,
    port_mapping: Mapping[int, Mapping[str, Any]] | None = None,
    cache_ttl: float = 10.0,
) -> list[dict[str, Any]]:
    """Détecte les ports TCP en écoute (dédupliqués) et sonde leurs titres web en parallèle."""
    mapping = port_mapping if port_mapping is not None else {}
    cache_key = (bool(external), _mapping_key(mapping))

    now = time.monotonic()
    if cache_ttl > 0:
        with _cache_lock:
            cached = _services_cache.get(cache_key)
            if cached and (now - cached[0]) < cache_ttl:
                return list(cached[1])

    try:
        connections = psutil.net_connections(kind="inet")
    except (psutil.AccessDenied, PermissionError, OSError) as exc:
        logger.warning("Lecture des ports en écoute refusée par le système : %s", exc)
        return []

    # Dédupliquer les ports (ex. IPv4 0.0.0.0 + IPv6 ::) AVANT tout sondage HTTP
    port_to_pid: dict[int, int | None] = {}
    for conn in connections:
        if conn.status != "LISTEN" or not getattr(conn, "laddr", None) or len(conn.laddr) < 2:
            continue
        port = conn.laddr[1]
        if port in IGNORED_PORTS:
            continue
        if port not in port_to_pid or (port_to_pid[port] is None and conn.pid is not None):
            port_to_pid[port] = conn.pid

    def _inspect_port(item: tuple[int, int | None]) -> dict[str, Any] | None:
        port, pid = item
        try:
            process_name = psutil.Process(pid).name().capitalize() if pid else "Service"
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            process_name = "Service"

        web_title = get_web_title(port)
        title = web_title or process_name

        if external and port in mapping:
            ext = mapping[port]
            scheme = ext.get("scheme", "http")
            url = f"{scheme}://{ext['host']}:{ext['port']}"
        else:
            url = f"http://127.0.0.1:{port}"

        return {"title": title, "port": port, "url": url}

    items = sorted(port_to_pid.items())
    if not items:
        services: list[dict[str, Any]] = []
    else:
        max_workers = min(8, len(items))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            services = [res for res in pool.map(_inspect_port, items) if res is not None]

    if cache_ttl > 0:
        with _cache_lock:
            _services_cache[cache_key] = (time.monotonic(), list(services))

    return services


def get_sys_stats() -> dict[str, float]:
    """Retourne les statistiques d'utilisation CPU, RAM et Disque (en %)."""
    return {
        "cpu": psutil.cpu_percent(),
        "ram": psutil.virtual_memory().percent,
        "disk": psutil.disk_usage("/").percent,
    }


def is_external_request() -> bool:
    """Détermine si la requête provient d'un hôte distant (hors localhost/127.0.0.1)."""
    if request.args.get("external") == "1":
        return True
    host = request.host.split(":", 1)[0].strip("[]").lower()
    return host not in {"127.0.0.1", "localhost", "::1"}


@monitor_bp.route("/api/services")
@login_required
def api_services():
    """Retourne la liste JSON des services locaux détectés."""
    external = is_external_request()
    mapping = current_app.config.get("EXTERNAL_PORT_MAPPING", {})
    cache_ttl = float(current_app.config.get("SERVICES_CACHE_TTL", 10.0))
    return jsonify(
        scan_active_services(external=external, port_mapping=mapping, cache_ttl=cache_ttl)
    )
