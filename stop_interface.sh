#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

PID_FILE=".home_dashboard.pid"

read_env_port() {
    if [[ -f ".env" ]]; then
        local line
        line="$(grep -E "^[[:space:]]*FLASK_PORT=" ".env" | tail -n 1 || true)"
        if [[ -n "$line" ]]; then
            local val="${line#*=}"
            val="${val//[\"\'[:space:]]/}"
            if [[ "$val" =~ ^[0-9]+$ ]]; then
                printf '%s' "$val"
                return
            fi
        fi
    fi
    printf '5000'
}

PORT="${FLASK_PORT:-$(read_env_port)}"
WAIT_SECONDS=10

stop_pid() {
    local pid="$1"
    if ! kill -0 "$pid" 2>/dev/null; then
        return 0
    fi

    echo "🛑 Envoi de SIGTERM au processus (PID: $pid)..."
    kill -TERM "$pid" 2>/dev/null || return 1

    local elapsed=0
    while kill -0 "$pid" 2>/dev/null && (( elapsed < WAIT_SECONDS )); do
        sleep 1
        elapsed=$((elapsed + 1))
    done

    if kill -0 "$pid" 2>/dev/null; then
        echo "⚠️  Le processus $pid n'a pas répondu après ${WAIT_SECONDS}s, envoi de SIGKILL..."
        kill -KILL "$pid" 2>/dev/null || return 1
        sleep 1
    fi

    ! kill -0 "$pid" 2>/dev/null
}

PIDS=()

if [[ -f "$PID_FILE" ]]; then
    SAVED_PID="$(tr -d '[:space:]' < "$PID_FILE")"
    if [[ "$SAVED_PID" =~ ^[0-9]+$ ]] && kill -0 "$SAVED_PID" 2>/dev/null; then
        PIDS+=("$SAVED_PID")
    fi
    rm -f "$PID_FILE"
fi

if (( ${#PIDS[@]} == 0 )); then
    echo "🔍 Recherche d'un processus en écoute sur le port TCP $PORT..."
    if command -v lsof >/dev/null 2>&1; then
        while IFS= read -r line; do
            [[ "$line" =~ ^[0-9]+$ ]] && PIDS+=("$line")
        done < <(lsof -t -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true)
    elif command -v fuser >/dev/null 2>&1; then
        for token in $(fuser "${PORT}/tcp" 2>/dev/null || true); do
            [[ "$token" =~ ^[0-9]+$ ]] && PIDS+=("$token")
        done
    else
        echo "❌ Aucun fichier PID actif et ni lsof ni fuser ne sont installés." >&2
        exit 1
    fi
fi

if (( ${#PIDS[@]} == 0 )); then
    echo "⚠️  Aucun serveur en écoute trouvé sur le port $PORT. L'interface est déjà arrêtée."
    exit 0
fi

FAILED=0
for pid in "${PIDS[@]}"; do
    if ! stop_pid "$pid"; then
        echo "❌ Impossible d'arrêter le processus PID $pid." >&2
        FAILED=1
    fi
done

if (( FAILED == 0 )); then
    echo "✅ Home Dashboard arrêté proprement."
    exit 0
else
    exit 1
fi
