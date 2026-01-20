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
import paramiko
import psutil
from flask import (Flask, render_template, redirect, url_for, request, 
                   jsonify, send_from_directory, abort, Response, flash)
from flask_login import (LoginManager, UserMixin, login_user, 
                         login_required, logout_user)
from flask_socketio import SocketIO
from werkzeug.security import check_password_hash
from werkzeug.utils import secure_filename

# Importation des configurations et services
from config_v2 import Config
from services.monitor_v2 import scan_active_services, get_sys_stats
from services.domotique_v2 import domotique_bp

# --- Blueprints importés pour découpage logique ---
from services.monitor_v2 import monitor_bp

# --- Initialisation de l'application ---
app = Flask(__name__)
app.config.from_object(Config)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

# --- Authentification ---
login_manager = LoginManager(app)
# login_manager.login_view = 'login'  # Supprimé car provoque une erreur de typage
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

# --- Auth routes ---
@app.route('/login', methods=['GET', 'POST'])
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

# --- Page d'accueil ---
@app.route('/')
@login_required
def index():
    return render_template('index_v2.html')

@app.route('/explorer')
@login_required
def explorer():
    base_path = os.path.abspath(Config.EXPLORER_ROOT)
    req_path = request.args.get('path', base_path)
    abs_path = os.path.abspath(req_path)

    if not abs_path.startswith(base_path):
        abort(403, "Accès non autorisé.")
    
    try:
        all_files = sorted(os.listdir(abs_path))
        visible_files = [f for f in all_files if not f.startswith('.')]

        items = []
        for name in visible_files:
            full_path = os.path.join(abs_path, name)
            items.append({
                "name": name,
                "path": full_path,
                "is_dir": os.path.isdir(full_path)
            })

        parent_path = os.path.dirname(abs_path)
        show_up_link = abs_path != base_path and parent_path.startswith(base_path)

        return render_template('explorer_v2.html', 
                               items=items, 
                               path=abs_path, 
                               parent_path=parent_path,
                               show_up_link=show_up_link)
    except FileNotFoundError:
        abort(404, "Le dossier n'existe pas.")
    except PermissionError:
        abort(403, "Permission refusée pour accéder à ce dossier.")

@app.route('/upload', methods=['POST'])
@login_required
def upload_file():
    base_path = os.path.abspath(Config.EXPLORER_ROOT)
    upload_path = request.form.get('path', base_path)
    
    if not os.path.abspath(upload_path).startswith(base_path) or not os.path.isdir(upload_path):
        flash("Tentative d'upload dans un dossier non autorisé.", "error")
        return redirect(url_for('explorer'))

    if 'file' not in request.files or request.files['file'].filename == '':
        flash("Aucun fichier sélectionné.", "error")
        return redirect(url_for('explorer', path=upload_path))

    file = request.files['file']
    filename = secure_filename(file.filename or "")
    if not filename:
        flash("Nom de fichier invalide.", "error")
        return redirect(url_for('explorer', path=upload_path))
    
    try:
        file.save(os.path.join(upload_path, filename))
        flash(f"Le fichier '{filename}' a été uploadé avec succès !", "success")
    except Exception as e:
        flash(f"Erreur lors de l'upload du fichier : {e}", "error")
        
    return redirect(url_for('explorer', path=upload_path))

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


def is_path_safe(path):
    abs_path = os.path.abspath(path)
    for allowed_dir in Config.ALLOWED_LOG_DIRS:
        if abs_path.startswith(os.path.abspath(allowed_dir)) and os.path.isfile(abs_path):
            return True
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

    device = next((d for d in app.config['DOMOTIQUE_DEVICES'] if d['id'] == device_id), None)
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

ssh_sessions = {}

@socketio.on('t_start')
def t_start(data):
    sid = data.get('sid')
    try:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect("127.0.0.1", username=os.getlogin(), port=22)
        channel = client.invoke_shell()
        ssh_sessions[sid] = (client, channel)
        def listen(c, r):
            while True:
                try:
                    if c.recv_ready():
                        socketio.emit('t_out', {'data': c.recv(1024).decode('utf-8', 'ignore')}, to=r)
                    time.sleep(0.01)
                except Exception:
                    break
        threading.Thread(target=listen, args=(channel, sid), daemon=True).start()
    except Exception as e:
        socketio.emit('t_out', {'data': f"\r\nErreur de connexion SSH: {e}\r\n"}, to=sid)

@socketio.on('t_in')
def t_in(data):
    sid = data.get('sid')
    if sid in ssh_sessions:
        ssh_sessions[sid][1].send(data['data'])

@socketio.on('disconnect')
def t_disconnect(data):
    sid = data.get('sid')
    if sid in ssh_sessions:
        client, _ = ssh_sessions.pop(sid)
        client.close()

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
            timeout=60,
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
    socketio.run(app, host='0.0.0.0', port=5000, allow_unsafe_werkzeug=True, debug=True)