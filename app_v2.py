# --- Version Finale Consolidée (Ollama) ---
# - L'IA Doctor utilise une instance Ollama locale (ex: Llama 3) au lieu de Hugging Face.
# - Correction de l'IndentationError dans la fonction t_start.
# - Intègre le module Domotique.
# - Améliore l'explorateur de fichiers (upload, lien parent, masquage des fichiers cachés).
# - Maintient toutes les corrections de sécurité et les fonctionnalités précédentes.
# - Réponse de l'IA en stream
# ---------------------------------------------------------------------------------

import os
import threading
import time
import re
import requests
import pty
import psutil
from flask import (Flask, render_template, redirect, url_for, request, 
                   jsonify, send_from_directory, abort, Response, flash)
from flask_login import (LoginManager, UserMixin, login_user, 
                         login_required, logout_user)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_socketio import SocketIO
from werkzeug.security import check_password_hash
from werkzeug.utils import secure_filename
from config_v2 import Config
from services.monitor_v2 import scan_active_services, get_sys_stats, monitor_bp
from services.explorer_bp import explorer_bp
from services.domotique_v2 import domotique_bp

# --- Initialisation de l'application ---
app = Flask(__name__)
app.config.from_object(Config)
# On force le mode 'threading' pour assurer la compatibilité avec les PTYs (terminaux) et éviter les blocages Eventlet
socketio = SocketIO(app, cors_allowed_origins=[], async_mode='threading')

# --- Authentification ---
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = "Veuillez vous connecter pour accéder à cette page."

class User(UserMixin):
    def __init__(self, id):
        self.id = id

@login_manager.user_loader
def load_user(user_id):
    return User(user_id) if user_id in Config.USERS else None

# --- Enregistrement des blueprints/services ---
app.register_blueprint(monitor_bp)
app.register_blueprint(domotique_bp)
app.register_blueprint(explorer_bp)

# --- Auth routes ---
limiter = Limiter(key_func=get_remote_address, app=app)
@app.route('/login', methods=['GET', 'POST'])
@limiter.limit("5 per minute")
def login():
    if request.method == 'POST':
        password = request.form.get('password', '')
        admin_hash = Config.USERS.get('admin')
        if admin_hash and check_password_hash(admin_hash, password):
            login_user(User('admin'))
            return redirect(url_for('index'))
        else:
            return render_template('login.html', error="Mot de passe incorrect.")
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

# --- Préchauffage IA ---
_ai_preload_started = False

def preload_ai_model():
    """Tâche de fond pour charger le modèle Ollama en mémoire."""
    print(f"🔄 Préchauffage du modèle IA ({Config.OLLAMA_MODEL}) en arrière-plan...")
    try:
        requests.post(
            Config.OLLAMA_API_URL,
            json={"model": Config.OLLAMA_MODEL, "prompt": " ", "stream": False},
            timeout=300
        )
        print(f"✅ Modèle IA ({Config.OLLAMA_MODEL}) chargé et prêt !")
    except Exception as e:
        print(f"⚠️ Impossible de pré-charger le modèle IA : {e}")

# --- Page d'accueil ---
@app.route('/')
@login_required
def index():
    global _ai_preload_started
    if not _ai_preload_started:
        socketio.start_background_task(preload_ai_model)
        _ai_preload_started = True
    return render_template('index_v2.html')


@app.route('/download')
@login_required
def download_file():
    base_path = os.path.abspath(Config.EXPLORER_ROOT)
    req_path = request.args.get('path')
    if not req_path:
        abort(400, "Chemin du fichier manquant.")

    abs_path = os.path.abspath(req_path)

    if not abs_path.startswith(base_path) or os.path.isdir(abs_path):
        abort(403, "Accès non autorisé.")
    
    try:
        return send_from_directory(os.path.dirname(abs_path), os.path.basename(abs_path), as_attachment=True)
    except FileNotFoundError:
        abort(404, "Le fichier n'existe pas.")

@app.route('/upload', methods=['POST'])
@login_required
def upload_file():
    if 'file' not in request.files:
        flash('Aucun fichier sélectionné')
        return redirect(url_for('explorer.explorer'))
    
    file = request.files['file']
    if file.filename == '':
        flash('Aucun fichier sélectionné')
        return redirect(url_for('explorer.explorer'))
        
    current_path = request.form.get('path', '')
    base_path = os.path.abspath(Config.EXPLORER_ROOT)
    target_dir = os.path.normpath(os.path.join(base_path, current_path))
    
    if not target_dir.startswith(base_path):
        abort(403, "Chemin non autorisé.")

    if file:
        filename = secure_filename(file.filename)
        file.save(os.path.join(target_dir, filename))
        flash(f'Fichier {filename} envoyé avec succès.')
        
    return redirect(url_for('explorer.explorer', path=current_path))

def is_path_safe(path: str) -> bool:
    """Vérifie si un chemin est autorisé en résolvant les liens symboliques."""
    try:
        abs_path = os.path.realpath(path)
        return any(
            abs_path.startswith(os.path.realpath(allowed_dir))
            for allowed_dir in Config.ALLOWED_LOG_DIRS
        ) and os.path.isfile(abs_path)
    except (OSError, RuntimeError):
        return False

@app.route('/logs', methods=['GET', 'POST'])
@login_required
def logs():
    file_path = request.form.get('file_path', '/var/log/syslog')
    lines, error_message = [], None

    if not is_path_safe(file_path):
        error_message = f"Accès non autorisé au fichier. Seuls les répertoires dans {Config.ALLOWED_LOG_DIRS} sont permis."
    else:
        try:
            with open(file_path, 'r', errors='ignore') as f:
                lines = f.readlines()[-5:]
        except Exception as e:
            error_message = f"Erreur de lecture du fichier : {e}"

    return render_template('logs_v2.html', lines=lines, file_path=file_path, error=error_message)

@app.route('/terminal')
@login_required
def terminal():
    return render_template('terminal_v2.html')

# --- Route de compatibilité pour corriger l'erreur de lien dans le template ---
@app.route('/explorer_redirect')
@login_required
def explorer():
    """Redirection pour supporter url_for('explorer') utilisé dans base_v2.html"""
    return redirect(url_for('explorer.explorer'))

@app.route('/domotique')
@login_required
def domotique_devices():
    return render_template('domotique_v2.html')

# --- API et WebSockets ---
def is_external_request():
    """Détecte si la requête est externe (paramètre ?external=1 ou host différent de localhost/127.0.0.1)."""
    if request.args.get('external') == '1':
        return True
    host = request.host.split(':')[0]
    return host not in ('127.0.0.1', 'localhost')

@app.route('/api/services')
@login_required
def api_services():
    external = is_external_request()
    return jsonify(scan_active_services(external=external))


@app.route('/api/domotique/toggle', methods=['POST'])
@login_required
def domotique_toggle():
    device_id = request.json.get('id')
    if not device_id:
        return jsonify({"success": False, "error": "ID de l'appareil manquant."}), 400

    device = next((d for d in app.config.get('DOMOTIQUE_DEVICES', []) if d['id'] == device_id), None)
    if not device:
        return jsonify({"success": False, "error": "Appareil non trouvé."}), 404

    try:
        requests.get(device['url'], timeout=3)
        return jsonify({"success": True, "message": f"Commande envoyée à {device['name']}."})
    except requests.RequestException as e:
        return jsonify({"success": False, "error": f"Impossible de contacter {device['name']}. Erreur: {e}"}), 500

# --- Correction WebSocket/SSH pour compatibilité Flask-SocketIO ---
from flask import has_request_context
import json

term_sessions = {}

@socketio.on('t_start')
def t_start(data):
    sid = request.sid
    if sid in term_sessions:
        return
    try:
        # On utilise pty pour spawner un vrai terminal (plus besoin de SSH local)
        (child_pid, fd) = pty.fork()
        if child_pid == 0:
            # Processus enfant : on lance le shell
            os.environ['TERM'] = 'xterm'
            shell = os.environ.get('SHELL', '/bin/bash')
            # On lance le shell en mode login (-l) pour avoir le prompt complet et charger le profil
            os.execv(shell, [shell, '-l'])
        else:
            # Processus parent : on lit la sortie
            term_sessions[sid] = fd
            socketio.emit('t_out', {'data': '\r\n\x1b[32m[Session Terminal Active]\x1b[0m\r\n'}, to=sid)
            
            def read_output(fd, sid):
                while True:
                    try:
                        # Lecture bloquante simple (plus robuste dans un thread natif)
                        output = os.read(fd, 1024)
                        if not output:
                            break
                        socketio.emit('t_out', {'data': output.decode('utf-8', 'ignore')}, to=sid)
                    except OSError:
                        break
                if sid in term_sessions:
                    del term_sessions[sid]
            # Utilisation d'un thread natif pour éviter les blocages avec eventlet/pty
            thread = threading.Thread(target=read_output, args=(fd, sid))
            thread.daemon = True
            thread.start()
    except Exception as e:
        socketio.emit('t_out', {'data': f"\r\nErreur de démarrage du terminal: {e}\r\n"}, to=sid)

@socketio.on('t_in')
def t_in(data):
    sid = request.sid
    if sid in term_sessions:
        fd = term_sessions[sid]
        try:
            os.write(fd, data['data'].encode())
        except OSError:
            pass

@socketio.on('disconnect')
def t_disconnect(data=None):
    sid = request.sid
    if sid in term_sessions:
        fd = term_sessions.pop(sid)
        os.close(fd)

@socketio.on('analyze_logs')
def handle_ai_analysis(data):
    sid = data.get('sid')
    logs_text = data.get('logs', '')[-2000:]
    prompt = f"""
En tant qu'expert administrateur système Linux, analyse les logs suivants.
1. Fournis un diagnostic clair et concis du problème principal.
2. Propose une ou plusieurs commandes de réparation dans des blocs de code markdown.

Logs à analyser :
---
{logs_text}
---
"""
    payload = {
        "model": Config.OLLAMA_MODEL,
        "prompt": prompt,
        "stream": True
    }
    try:
        response = requests.post(
            Config.OLLAMA_API_URL,
            json=payload,
            timeout=300,  # Augmenté à 5min pour permettre le chargement du modèle en mémoire
            stream=True
        )
        response.raise_for_status()
        for line in response.iter_lines():
            if line:
                try:
                    chunk = json.loads(line)
                    content = chunk.get('response', '')
                    if content:
                        socketio.emit('ai_chunk', {'chunk': content}, to=sid)
                except json.JSONDecodeError:
                    continue
        socketio.emit('ai_stream_end', to=sid)
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 404:
            error_msg = f"Le modèle IA '{Config.OLLAMA_MODEL}' n'est pas installé sur le serveur. Lancez la commande : `ollama pull {Config.OLLAMA_MODEL}`"
        else:
            error_msg = f"Erreur HTTP Ollama : {e}"
        socketio.emit('ai_chunk', {'chunk': f"\n**Erreur :** {error_msg}"}, to=sid)
        socketio.emit('ai_stream_end', to=sid)
    except requests.exceptions.ConnectionError:
        error_msg = "Connexion refusée. Le serveur Ollama est-il bien en cours d'exécution ?"
        socketio.emit('ai_chunk', {'chunk': f"\n**Erreur :** {error_msg}"}, to=sid)
        socketio.emit('ai_stream_end', to=sid)
    except Exception as e:
        socketio.emit('ai_chunk', {'chunk': f"\n**Erreur inattendue :** {e}"}, to=sid)
        socketio.emit('ai_stream_end', to=sid)

def background_stats_emitter():
    while True:
        socketio.emit('sys_stats', get_sys_stats())
        socketio.sleep(2)

# --- Démarrage de l'application ---
if __name__ == '__main__':
    socketio.start_background_task(background_stats_emitter)
    socketio.run(app, host='0.0.0.0', port=5000, debug=False, allow_unsafe_werkzeug=True)