"""Application principale Flask + Socket.IO (Home Dashboard)."""

from __future__ import annotations

import atexit
import logging
import os
import threading
from collections.abc import Mapping
from typing import Any

from flask import (
    Flask,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from flask_socketio import join_room
from flask_wtf.csrf import CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash

from config_v2 import build_config
from services.ai_engine import AIAnalysisError, preload_model, stream_log_analysis
from services.domotique_v2 import domotique_bp
from services.explorer_bp import explorer_bp
from services.extensions import csrf, limiter, login_manager, socketio
from services.models import User
from services.monitor_v2 import get_sys_stats, monitor_bp
from services.path_utils import (
    is_safe_next_url,
    list_log_files,
    resolve_within_any,
    tail_lines,
)
from services.terminal import TerminalManager

logger = logging.getLogger(__name__)

AUTHENTICATED_ROOM = "authenticated"
_socketio_handlers_registered = False


def _configure_logging(app: Flask) -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        )
    app.logger.setLevel(logging.INFO)


def _wants_json_response() -> bool:
    if request.path.startswith("/api/"):
        return True
    best = request.accept_mimetypes.best_match(["application/json", "text/html"])
    return (
        best == "application/json"
        and request.accept_mimetypes[best] > request.accept_mimetypes["text/html"]
    )


def _get_terminal_manager() -> TerminalManager:
    return current_app.extensions["terminal_manager"]


def _ensure_stats_emitter(app: Flask) -> None:
    """Démarre l'émetteur de stats système une seule fois (compatible Gunicorn)."""
    if app.config.get("TESTING") or app.config.get("DISABLE_BACKGROUND_TASKS"):
        return
    state = app.extensions["bg_state"]
    with state["lock"]:
        if state["stats_started"]:
            return
        state["stats_started"] = True

    def _emit_loop() -> None:
        while not state["stop_event"].is_set():
            try:
                socketio.emit("sys_stats", get_sys_stats(), to=AUTHENTICATED_ROOM)
            except Exception:
                logger.debug("Erreur lors de l'émission sys_stats.", exc_info=True)
            socketio.sleep(2)

    socketio.start_background_task(_emit_loop)


def _maybe_preload_ai(app: Flask) -> None:
    """Précharge le modèle Ollama en arrière-plan uniquement si OLLAMA_PRELOAD=1."""
    if (
        not app.config.get("OLLAMA_PRELOAD")
        or app.config.get("TESTING")
        or app.config.get("DISABLE_BACKGROUND_TASKS")
    ):
        return
    state = app.extensions["bg_state"]
    with state["lock"]:
        if state["ai_preload_started"]:
            return
        state["ai_preload_started"] = True

    api_url = app.config["OLLAMA_API_URL"]
    model = app.config["OLLAMA_MODEL"]
    socketio.start_background_task(preload_model, api_url=api_url, model=model)


def _register_socketio_handlers() -> None:
    global _socketio_handlers_registered
    if _socketio_handlers_registered:
        return
    _socketio_handlers_registered = True

    @socketio.on("connect")
    def handle_connect(_auth=None):
        if not current_user.is_authenticated:
            logger.warning("Connexion Socket.IO refusée (utilisateur non authentifié).")
            return False
        join_room(AUTHENTICATED_ROOM)
        app = current_app._get_current_object()  # type: ignore[attr-defined]
        _ensure_stats_emitter(app)
        return True

    @socketio.on("t_start")
    def handle_t_start(data=None):
        if not current_user.is_authenticated:
            return False
        sid = request.sid
        payload = data if isinstance(data, dict) else {}
        rows = payload.get("rows", 24)
        cols = payload.get("cols", 80)

        manager = _get_terminal_manager()
        try:
            started = manager.start_session(
                sid,
                on_output=lambda target_sid, text: socketio.emit(
                    "t_out", {"data": text}, to=target_sid
                ),
                on_exit=lambda target_sid: socketio.emit(
                    "t_out",
                    {"data": "\r\n\x1b[33m[Session Terminal Terminée]\x1b[0m\r\n"},
                    to=target_sid,
                ),
                rows=rows,
                cols=cols,
            )
            if started:
                socketio.emit(
                    "t_out",
                    {"data": "\r\n\x1b[32m[Session Terminal Active]\x1b[0m\r\n"},
                    to=sid,
                )
        except Exception as exc:
            logger.warning("Échec du démarrage de session PTY (%s) : %s", sid, exc)
            socketio.emit(
                "t_out",
                {"data": "\r\n\x1b[31mErreur de démarrage du terminal.\x1b[0m\r\n"},
                to=sid,
            )

    @socketio.on("t_in")
    def handle_t_in(data):
        if not current_user.is_authenticated:
            return False
        if not isinstance(data, dict):
            return None
        text = data.get("data")
        if not isinstance(text, str):
            return None
        _get_terminal_manager().write(request.sid, text)

    @socketio.on("t_resize")
    def handle_t_resize(data):
        if not current_user.is_authenticated:
            return False
        if not isinstance(data, dict):
            return None
        _get_terminal_manager().resize(request.sid, data.get("rows", 24), data.get("cols", 80))

    @socketio.on("disconnect")
    def handle_disconnect(_reason=None):
        _get_terminal_manager().close_session(request.sid)

    @socketio.on("analyze_logs")
    def handle_ai_analysis(data):
        if not current_user.is_authenticated:
            return False
        # Toujours utiliser request.sid (ne jamais faire confiance à un sid fourni par le client)
        sid = request.sid
        if not isinstance(data, dict):
            socketio.emit("ai_chunk", {"chunk": "\n**Erreur :** Requête invalide."}, to=sid)
            socketio.emit("ai_stream_end", to=sid)
            return None

        logs_text = data.get("logs", "")
        if not isinstance(logs_text, str) or not logs_text.strip():
            socketio.emit(
                "ai_chunk",
                {"chunk": "\n**Erreur :** Aucun log à analyser."},
                to=sid,
            )
            socketio.emit("ai_stream_end", to=sid)
            return None

        api_url = current_app.config["OLLAMA_API_URL"]
        model = current_app.config["OLLAMA_MODEL"]
        run_sync = bool(current_app.config.get("TESTING"))

        def _run_analysis() -> None:
            try:
                for content in stream_log_analysis(
                    logs_text, api_url=api_url, model=model, timeout=300
                ):
                    socketio.emit("ai_chunk", {"chunk": content}, to=sid)
            except AIAnalysisError as exc:
                socketio.emit("ai_chunk", {"chunk": f"\n**Erreur :** {exc}"}, to=sid)
            except Exception:
                logger.exception("Erreur inattendue lors de l'analyse IA des logs.")
                socketio.emit(
                    "ai_chunk",
                    {"chunk": "\n**Erreur :** Une erreur interne est survenue."},
                    to=sid,
                )
            finally:
                socketio.emit("ai_stream_end", to=sid)

        if run_sync:
            _run_analysis()
        else:
            socketio.start_background_task(_run_analysis)


def create_app(
    config_override: Mapping[str, Any] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    load_env_file: bool = True,
) -> Flask:
    """Fabrique d'application Flask (facilite les tests isolés et Gunicorn)."""
    app = Flask(__name__)
    cfg = build_config(
        environ=environ,
        load_env_file=load_env_file,
        overrides=config_override,
    )
    app.config.update(cfg)
    _configure_logging(app)

    # État isolé par instance d'application
    terminal_manager = TerminalManager()
    app.extensions["terminal_manager"] = terminal_manager
    app.extensions["bg_state"] = {
        "lock": threading.Lock(),
        "stats_started": False,
        "ai_preload_started": False,
        "stop_event": threading.Event(),
    }
    atexit.register(terminal_manager.close_all)

    # Initialisation des extensions
    csrf.init_app(app)
    limiter.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "login"
    login_manager.login_message = "Veuillez vous connecter pour accéder à cette page."
    login_manager.login_message_category = "info"

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        return User(user_id) if user_id in current_app.config.get("USERS", {}) else None

    # Enregistrer les handlers AVANT init_app afin qu'ils soient stockés dans
    # socketio.handlers et rejoués pour chaque nouvelle instance create_app().
    _register_socketio_handlers()
    # Mode threading conservé pour la compatibilité PTY (utiliser Gunicorn -k gthread)
    socketio.init_app(
        app,
        cors_allowed_origins=app.config["SOCKETIO_CORS_ALLOWED_ORIGINS"],
        async_mode="threading",
    )

    # Appliquer ProxyFix APRÈS socketio.init_app afin qu'Engine.IO (/socket.io/)
    # reçoive aussi les en-têtes X-Forwarded-Proto / X-Forwarded-Host / X-Forwarded-For.
    if app.config.get("TRUST_PROXY"):
        app.wsgi_app = ProxyFix(  # type: ignore[method-assign]
            app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1
        )

    # Blueprints fonctionnels
    app.register_blueprint(monitor_bp)
    app.register_blueprint(domotique_bp)
    app.register_blueprint(explorer_bp)

    # En-têtes de sécurité HTTP
    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    # --- Routes principales & authentification ---
    @app.route("/login", methods=["GET", "POST"])
    @limiter.limit("5 per minute", methods=["POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("index"))

        error: str | None = None
        if request.method == "POST":
            password = request.form.get("password", "")
            admin_hash = current_app.config.get("USERS", {}).get("admin")
            if admin_hash and check_password_hash(admin_hash, password):
                login_user(User("admin"))
                next_url = request.args.get("next") or request.form.get("next")
                if is_safe_next_url(next_url):
                    return redirect(next_url)  # type: ignore[arg-type]
                return redirect(url_for("index"))
            error = "Mot de passe incorrect."

        return render_template("login.html", error=error, next_url=request.args.get("next", ""))

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        flash("Vous avez été déconnecté.", "info")
        return redirect(url_for("login"))

    @app.route("/")
    @login_required
    def index():
        _maybe_preload_ai(app)
        return render_template("index_v2.html")

    @app.route("/logs", methods=["GET", "POST"])
    @login_required
    def logs():
        allowed_dirs = current_app.config["ALLOWED_LOG_DIRS"]
        default_lines = int(current_app.config.get("LOG_DEFAULT_LINES", 100))
        available_logs = list_log_files(allowed_dirs)
        default_path = available_logs[0] if available_logs else os.path.join(allowed_dirs[0], "syslog")

        raw_path = (
            request.form.get("file_path", "").strip()
            if request.method == "POST"
            else request.args.get("file_path", "").strip()
        )
        file_path = raw_path or default_path

        raw_count = request.form.get("lines") if request.method == "POST" else request.args.get("lines")
        try:
            line_count = max(10, min(1000, int(raw_count))) if raw_count else default_lines
        except ValueError:
            line_count = default_lines

        lines: list[str] = []
        error_message: str | None = None

        resolved = resolve_within_any(allowed_dirs, file_path)
        if resolved is None:
            error_message = (
                "Accès non autorisé au fichier. "
                f"Seuls les répertoires dans {allowed_dirs} sont permis."
            )
        elif not os.path.exists(resolved):
            error_message = f"Fichier introuvable : {file_path}"
        elif not os.path.isfile(resolved):
            error_message = f"Le chemin demandé n'est pas un fichier régulier : {file_path}"
        else:
            try:
                lines = tail_lines(resolved, max_lines=line_count)
            except PermissionError:
                error_message = f"Permission refusée pour lire : {resolved}"
            except OSError as exc:
                logger.warning("Erreur de lecture du log %s : %s", resolved, exc)
                error_message = "Erreur lors de la lecture du fichier de log."

        return render_template(
            "logs_v2.html",
            lines=lines,
            file_path=file_path,
            line_count=line_count,
            available_logs=available_logs,
            error=error_message,
        )

    @app.route("/terminal")
    @login_required
    def terminal():
        return render_template("terminal_v2.html")

    # --- Gestionnaires d'erreurs propres ---
    @app.errorhandler(CSRFError)
    def handle_csrf_error(_exc: CSRFError):
        if _wants_json_response():
            return jsonify({"error": "Jeton CSRF manquant ou invalide."}), 400
        return (
            render_template(
                "error.html",
                code=400,
                title="Requête rejetée (CSRF)",
                message="Le jeton de sécurité a expiré ou est invalide. Rechargez la page puis réessayez.",
            ),
            400,
        )

    @app.errorhandler(413)
    def handle_file_too_large(_exc):
        max_mb = current_app.config.get("MAX_UPLOAD_MB", 100)
        if _wants_json_response():
            return jsonify({"error": f"Fichier trop volumineux (limite : {max_mb} Mo)."}), 413
        return (
            render_template(
                "error.html",
                code=413,
                title="Fichier trop volumineux",
                message=f"La taille maximale autorisée pour un upload est de {max_mb} Mo.",
            ),
            413,
        )

    @app.errorhandler(429)
    def handle_rate_limit(_exc):
        if _wants_json_response():
            return jsonify({"error": "Trop de requêtes. Veuillez patienter avant de réessayer."}), 429
        return (
            render_template(
                "error.html",
                code=429,
                title="Trop de tentatives",
                message="Vous avez dépassé la limite de requêtes autorisées. Patientez une minute avant de réessayer.",
            ),
            429,
        )

    return app


if __name__ == "__main__":
    application = create_app()
    host = application.config["FLASK_HOST"]
    port = application.config["FLASK_PORT"]
    logger.warning(
        "Démarrage avec le serveur de développement Werkzeug sur %s:%d. "
        "Pour la production, utilisez Gunicorn : "
        "gunicorn --worker-class gthread --workers 1 --threads 8 --bind 127.0.0.1:%d wsgi:app",
        host,
        port,
        port,
    )
    socketio.run(application, host=host, port=port, debug=False, allow_unsafe_werkzeug=True)
