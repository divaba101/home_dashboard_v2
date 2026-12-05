"""Chargement et validation centralisés de la configuration (sans effets de bord à l'import)."""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
from collections.abc import Mapping
from typing import Any

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

logger = logging.getLogger(__name__)

INSECURE_SECRET_KEYS = frozenset(
    {
        "",
        "Dev_Secret_Key_Change_Me",
        "ChangeMoi_JeSuisUneCleSecreteTresLongue",
    }
)

INSECURE_ADMIN_PASSWORDS = frozenset(
    {
        "",
        "admin",
        "MonSuperMotDePasse",
    }
)

_HOSTNAME_RE = re.compile(r"^[A-Za-z0-9.-]+$")


def _env_bool(env: Mapping[str, str], key: str, default: bool = False) -> bool:
    raw = env.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(
    env: Mapping[str, str],
    key: str,
    default: int,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    raw = env.get(key)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        logger.warning("Valeur entière invalide pour %s (%r), fallback sur %d.", key, raw, default)
        return default
    if minimum is not None and value < minimum:
        return minimum
    if maximum is not None and value > maximum:
        return maximum
    return value


def parse_external_port_mapping(raw: str | Mapping[Any, Any] | None) -> dict[int, dict[str, Any]]:
    """Parse et valide EXTERNAL_PORT_MAPPING depuis JSON ou dict."""
    if not raw:
        return {}
    data: Any
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return {}
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            logger.warning("EXTERNAL_PORT_MAPPING JSON invalide ; mapping ignoré.")
            return {}
    elif isinstance(raw, Mapping):
        data = raw
    else:
        logger.warning("EXTERNAL_PORT_MAPPING doit être un objet JSON ; mapping ignoré.")
        return {}

    if not isinstance(data, Mapping):
        logger.warning("EXTERNAL_PORT_MAPPING doit être un dictionnaire ; mapping ignoré.")
        return {}

    parsed: dict[int, dict[str, Any]] = {}
    for raw_port, entry in data.items():
        if not isinstance(entry, Mapping):
            continue
        try:
            internal_port = int(raw_port)
            external_port = int(entry.get("port", 0))
        except (TypeError, ValueError):
            logger.warning("Entrée EXTERNAL_PORT_MAPPING ignorée (port invalide) : %r", raw_port)
            continue

        host = str(entry.get("host", "")).strip()
        if (
            not (1 <= internal_port <= 65535)
            or not (1 <= external_port <= 65535)
            or not host
            or not _HOSTNAME_RE.fullmatch(host)
        ):
            logger.warning("Entrée EXTERNAL_PORT_MAPPING ignorée (valeurs invalides) : %r", raw_port)
            continue

        scheme = str(entry.get("scheme", "http")).strip().lower()
        if scheme not in {"http", "https"}:
            scheme = "http"

        parsed[internal_port] = {"host": host, "port": external_port, "scheme": scheme}

    return parsed


def _parse_allowed_log_dirs(env: Mapping[str, str]) -> list[str]:
    multi = env.get("ALLOWED_LOG_DIRS", "").strip()
    if multi:
        dirs = [d.strip() for d in multi.split(",") if d.strip()]
        if dirs:
            return dirs
    single = env.get("LOG_DIR", "/var/log").strip()
    return [single or "/var/log"]


def _parse_cors_origins(raw: str | list[str] | None) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [o.strip() for o in raw if isinstance(o, str) and o.strip()]
    return [o.strip() for o in raw.split(",") if o.strip()]


def build_config(
    *,
    environ: Mapping[str, str] | None = None,
    load_env_file: bool = True,
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Construit et valide le dictionnaire de configuration Flask.

    Refuse de démarrer si SECRET_KEY ou ADMIN_PASSWORD sont absents ou égaux aux
    valeurs d'exemple, sauf si ALLOW_INSECURE_DEFAULTS=1 (développement local).
    Le mot de passe administrateur en clair n'est jamais conservé dans la config.
    """
    if environ is None:
        if load_env_file:
            load_dotenv()
        env: Mapping[str, str] = os.environ
    else:
        env = environ

    override_map = dict(overrides) if overrides else {}
    allow_insecure = bool(
        override_map.pop(
            "ALLOW_INSECURE_DEFAULTS",
            _env_bool(env, "ALLOW_INSECURE_DEFAULTS", False),
        )
    )

    # --- SECRET_KEY ---
    raw_secret = override_map.pop("SECRET_KEY", env.get("SECRET_KEY", ""))
    secret_key = raw_secret.strip() if isinstance(raw_secret, str) else ""
    if secret_key in INSECURE_SECRET_KEYS:
        if allow_insecure:
            secret_key = secrets.token_hex(32)
            logger.warning(
                "ALLOW_INSECURE_DEFAULTS=1 : SECRET_KEY manquante ou par défaut ; "
                "clé éphémère aléatoire générée pour cette session uniquement."
            )
        else:
            raise RuntimeError(
                "SECRET_KEY manquante ou non sécurisée. Définissez une clé aléatoire forte "
                "dans .env (voir .env.example) ou activez ALLOW_INSECURE_DEFAULTS=1 en local."
            )

    # --- Utilisateurs (uniquement sous forme de hash, jamais en clair) ---
    override_users = override_map.pop("USERS", None)
    raw_admin_pwd = override_map.pop("ADMIN_PASSWORD", env.get("ADMIN_PASSWORD", ""))
    if override_users is not None:
        users = dict(override_users)
    else:
        admin_pwd = raw_admin_pwd if isinstance(raw_admin_pwd, str) else ""
        if admin_pwd.strip() in INSECURE_ADMIN_PASSWORDS:
            if allow_insecure:
                admin_pwd = "admin"  # noqa: S105
                logger.warning(
                    "ALLOW_INSECURE_DEFAULTS=1 : mot de passe admin par défaut actif. "
                    "Ne jamais utiliser en production !"
                )
            else:
                raise RuntimeError(
                    "ADMIN_PASSWORD manquant ou égal à une valeur par défaut. "
                    "Configurez un mot de passe robuste dans .env (voir .env.example) "
                    "ou activez ALLOW_INSECURE_DEFAULTS=1 en local."
                )
        users = {"admin": generate_password_hash(admin_pwd)}

    session_secure = _env_bool(env, "SESSION_COOKIE_SECURE", False)
    max_upload_mb = _env_int(env, "MAX_UPLOAD_MB", 100, minimum=1, maximum=4096)

    config: dict[str, Any] = {
        "SECRET_KEY": secret_key,
        "USERS": users,
        # Cookies & CSRF
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": session_secure,
        "REMEMBER_COOKIE_HTTPONLY": True,
        "REMEMBER_COOKIE_SAMESITE": "Lax",
        "REMEMBER_COOKIE_SECURE": session_secure,
        "WTF_CSRF_ENABLED": True,
        "WTF_CSRF_TIME_LIMIT": 3600,
        # Serveur & Proxy
        "FLASK_HOST": env.get("FLASK_HOST", "0.0.0.0").strip() or "0.0.0.0",  # noqa: S104
        "FLASK_PORT": _env_int(env, "FLASK_PORT", 5000, minimum=1, maximum=65535),
        "TRUST_PROXY": _env_bool(env, "TRUST_PROXY", False),
        "SOCKETIO_CORS_ALLOWED_ORIGINS": _parse_cors_origins(
            env.get("SOCKETIO_CORS_ALLOWED_ORIGINS", "")
        ),
        # Système
        "EXPLORER_ROOT": env.get("EXPLORER_ROOT", "/srv/data").strip() or "/srv/data",
        "MAX_CONTENT_LENGTH": max_upload_mb * 1024 * 1024,
        "MAX_UPLOAD_MB": max_upload_mb,
        "ALLOWED_LOG_DIRS": _parse_allowed_log_dirs(env),
        "LOG_DEFAULT_LINES": _env_int(env, "LOG_DEFAULT_LINES", 100, minimum=10, maximum=1000),
        "LOCAL_SUBNET": env.get("LOCAL_SUBNET", "192.168.1.0/24").strip() or "192.168.1.0/24",
        "EXTERNAL_PORT_MAPPING": parse_external_port_mapping(env.get("EXTERNAL_PORT_MAPPING")),
        "SERVICES_CACHE_TTL": 10.0,
        # Rate limiter
        "RATELIMIT_STORAGE_URI": env.get("RATELIMIT_STORAGE_URI", "memory://").strip()
        or "memory://",
        # Ollama (IA Doctor)
        "OLLAMA_API_URL": env.get("OLLAMA_API_URL", "http://127.0.0.1:11434/api/generate").strip()
        or "http://127.0.0.1:11434/api/generate",
        "OLLAMA_MODEL": env.get("OLLAMA_MODEL", "llama3").strip() or "llama3",
        "OLLAMA_PRELOAD": _env_bool(env, "OLLAMA_PRELOAD", False),
        # Home Assistant
        "HA_URL": (env.get("HA_URL", "http://localhost:8123").strip() or "http://localhost:8123").rstrip(
            "/"
        ),
        "HA_TOKEN": env.get("HA_TOKEN", "").strip(),
    }

    if "EXTERNAL_PORT_MAPPING" in override_map:
        override_map["EXTERNAL_PORT_MAPPING"] = parse_external_port_mapping(
            override_map["EXTERNAL_PORT_MAPPING"]
        )
    if "SOCKETIO_CORS_ALLOWED_ORIGINS" in override_map:
        override_map["SOCKETIO_CORS_ALLOWED_ORIGINS"] = _parse_cors_origins(
            override_map["SOCKETIO_CORS_ALLOWED_ORIGINS"]
        )
    if "HA_URL" in override_map and isinstance(override_map["HA_URL"], str):
        override_map["HA_URL"] = override_map["HA_URL"].strip().rstrip("/")

    # Ne jamais conserver un mot de passe en clair via overrides
    override_map.pop("ADMIN_PWD", None)
    config.update(override_map)
    return config
