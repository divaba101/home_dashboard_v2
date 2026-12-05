#!/usr/bin/env bash
set -euo pipefail

# Se placer dans le dossier du projet
cd "$(dirname "$0")"

LOG_FILE="home_dashboard_interface.log"
PID_FILE=".home_dashboard.pid"
VENV_ACTIVATE=".venv/bin/activate"

if [[ ! -f "$VENV_ACTIVATE" ]]; then
    echo "❌ Environnement virtuel introuvable ($VENV_ACTIVATE)." >&2
    echo "   Créez-le d'abord : python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt" >&2
    exit 1
fi

if [[ ! -f ".env" && "${ALLOW_INSECURE_DEFAULTS:-0}" != "1" ]]; then
    echo "❌ Fichier .env introuvable. Copiez .env.example vers .env et configurez SECRET_KEY et ADMIN_PASSWORD." >&2
    exit 1
fi

read_env_var() {
    local key="$1"
    local default="$2"
    if [[ -f ".env" ]]; then
        local line
        line="$(grep -E "^[[:space:]]*${key}=" ".env" | tail -n 1 || true)"
        if [[ -n "$line" ]]; then
            local val="${line#*=}"
            val="${val%\"}"
            val="${val#\"}"
            val="${val%\'}"
            val="${val#\'}"
            val="${val%$'\r'}"
            if [[ -n "$val" ]]; then
                printf '%s' "$val"
                return
            fi
        fi
    fi
    printf '%s' "$default"
}

HOST="${FLASK_HOST:-$(read_env_var FLASK_HOST 0.0.0.0)}"
PORT="${FLASK_PORT:-$(read_env_var FLASK_PORT 5000)}"

# Empêcher un double lancement si le PID enregistré est encore actif
if [[ -f "$PID_FILE" ]]; then
    OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
        echo "⚠️  Home Dashboard semble déjà lancé (PID: $OLD_PID)." >&2
        exit 1
    fi
    rm -f "$PID_FILE"
fi

# shellcheck disable=SC1090
source "$VENV_ACTIVATE"

if command -v gunicorn >/dev/null 2>&1; then
    nohup gunicorn \
        --worker-class gthread \
        --workers 1 \
        --threads 8 \
        --timeout 120 \
        --bind "${HOST}:${PORT}" \
        wsgi:app >> "$LOG_FILE" 2>&1 &
else
    echo "⚠️  gunicorn non détecté, démarrage via python3 app_v2.py (développement uniquement)."
    nohup python3 app_v2.py >> "$LOG_FILE" 2>&1 &
fi

APP_PID=$!
echo "$APP_PID" > "$PID_FILE"

sleep 1
if ! kill -0 "$APP_PID" 2>/dev/null; then
    rm -f "$PID_FILE"
    echo "❌ Le serveur s'est arrêté immédiatement. Consultez $LOG_FILE :" >&2
    tail -n 20 "$LOG_FILE" >&2 || true
    exit 1
fi

echo "🚀 Home Dashboard lancé sur http://${HOST}:${PORT} (PID: ${APP_PID})"
echo "📄 Logs : ${LOG_FILE}"
