# 🌲 Home Dashboard

> **Tableau de bord web centralisé pour serveur Linux**  
> *Monitore, explore, diagnostique et pilote ton serveur maison depuis un seul onglet (utilisable 100 % hors-ligne sur LAN).*

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?style=for-the-badge&logo=python)
![Flask](https://img.shields.io/badge/Flask-3.x-green?style=for-the-badge&logo=flask)
![UI](https://img.shields.io/badge/UI-Glassmorphism-lightgrey?style=for-the-badge)
![License](https://img.shields.io/badge/License-MIT-blue?style=for-the-badge)

## 🌟 Fonctionnalités

*   **📊 Monitoring temps réel** : CPU, RAM et Disque mis à jour via WebSocket (`Flask-SocketIO`), et découverte parallèle avec cache des services TCP locaux en écoute.
*   **📂 Explorateur de fichiers** : Navigation sécurisée dans `EXPLORER_ROOT` (protection contre les traversées de chemin et liens symboliques externes), taille/date des fichiers, téléchargement et upload protégé contre l'écrasement accidentel.
*   **🤖 IA Doctor** : Lecture bornée des dernières lignes de logs (50 à 500 lignes sans charger tout le fichier en RAM) et diagnostic en streaming via une instance locale d'[Ollama](https://ollama.com/), avec rendu Markdown assaini (`DOMPurify`).
*   **🏠 Domotique** : Scan ping du sous-réseau local (`nmap -sn`) et consultation des entités [Home Assistant](https://www.home-assistant.io/) via son API REST.
*   **💻 Terminal web (PTY local)** : Shell interactif local (`pty.openpty` + `xterm.js` redimensionnable) lancé directement sur le serveur (sans passer par SSH).
*   **🔌 Autonome sur LAN** : Les bibliothèques front-end (`socket.io`, `chart.js`, `xterm`, `marked`, `dompurify`) sont vendored dans `static/vendor/` — aucun CDN externe requis.

---

## 🛠️ Installation

### 1. Prérequis système

*   **OS** : **Linux / POSIX** requis (le terminal web utilise `pty`, `termios` et `fcntl`). Windows n'est pas supporté nativement (utilisez **WSL2** si nécessaire).
*   **Python** : `3.10+` et `pip` (`python3-venv`).
*   **Outils système** :
    *   `nmap` — requis pour le scan réseau (`/api/domotique/scan`) :
        ```bash
        sudo apt update && sudo apt install -y nmap
        ```
    *   `lsof` ou `fuser` — optionnel (fallback pour `./stop_interface.sh` en l'absence de fichier PID).
*   **IA locale (optionnel)** : installez [Ollama](https://ollama.com/), démarrez le service et téléchargez le modèle configuré :
    ```bash
    ollama pull llama3
    ```

### 2. Cloner et installer

```bash
git clone https://github.com/divaba101/home_dashboard_v2.git
cd home_dashboard_v2

python3 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
```

### 3. Configuration (`.env`)

L'application **refuse de démarrer** tant que `SECRET_KEY` et `ADMIN_PASSWORD` ne sont pas définis avec des valeurs robustes (sauf si `ALLOW_INSECURE_DEFAULTS=1` en développement local).

1. Copiez le modèle :
   ```bash
   cp .env.example .env
   ```
2. Générez une clé secrète forte :
   ```bash
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```
3. Éditez `.env` :
   * `SECRET_KEY` : la clé générée ci-dessus.
   * `ADMIN_PASSWORD` : mot de passe de l'unique compte (`admin`).
   * `EXPLORER_ROOT` : dossier racine accessible dans l'explorateur (ex. `/srv/data`).
   * `LOG_DIR` (ou `ALLOWED_LOG_DIRS` séparés par des virgules) : répertoire(s) de logs autorisés (ex. `/var/log`).
   * `LOCAL_SUBNET` : sous-réseau pour le scan `nmap` (ex. `192.168.1.0/24`).
   * `EXTERNAL_PORT_MAPPING` *(optionnel)* : mapping JSON des ports internes vers vos hôtes/ports externes, ex. :
     ```env
     EXTERNAL_PORT_MAPPING={"5000":{"host":"dashboard.example.com","port":25000},"8000":{"host":"dashboard.example.com","port":18000}}
     ```
   * `OLLAMA_PRELOAD=1` *(optionnel)* : précharge le modèle IA en mémoire à la première visite de `/`.
   * `HA_URL` et `HA_TOKEN` *(optionnel)* : URL et jeton longue durée Home Assistant.
   * `TRUST_PROXY=1` et `SESSION_COOKIE_SECURE=1` : à activer derrière un reverse proxy HTTPS.

---

## 🚀 Lancement et arrêt

Assurez-vous que les scripts sont exécutables :
```bash
chmod +x lancer_interface.sh stop_interface.sh
```

Démarrer (utilise **Gunicorn** en mode `gthread`, 1 worker / 8 threads, compatible PTY et WebSocket) :
```bash
./lancer_interface.sh
```

Arrêter proprement (`SIGTERM`, puis `SIGKILL` si nécessaire) :
```bash
./stop_interface.sh
```

Lancement manuel (production Gunicorn) :
```bash
source .venv/bin/activate
gunicorn --worker-class gthread --workers 1 --threads 8 --timeout 120 --bind 127.0.0.1:5000 wsgi:app
```

> **Note :** conservez `--workers 1` (multi-threads `gthread`) car les sessions de terminal PTY sont stockées en mémoire dans le processus serveur et `async_mode='threading'` est incompatible avec `eventlet`.

Développement local rapide (serveur Werkzeug) :
```bash
python3 app_v2.py
```

Un exemple de service **systemd** est fourni dans `deploy/home-dashboard.service.example`.

👉 Ouvrez ensuite `http://localhost:5000` (identifiant : `admin`).

---

## 🔒 Déploiement derrière un Reverse Proxy Nginx (HTTPS + WebSocket)

Ne jamais exposer ce tableau de bord directement sur Internet sans VPN ou Reverse Proxy TLS. Dans `.env`, activez `TRUST_PROXY=1` et `SESSION_COOKIE_SECURE=1`, puis configurez Nginx :

```nginx
server {
    listen 443 ssl http2;
    server_name dashboard.example.com;

    ssl_certificate     /etc/letsencrypt/live/dashboard.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/dashboard.example.com/privkey.pem;

    client_max_body_size 100M;

    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location /socket.io/ {
        proxy_pass http://127.0.0.1:5000/socket.io/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 360s;
    }
}
```

> Si vous accédez au tableau de bord depuis une origine distincte, déclarez-la dans `SOCKETIO_CORS_ALLOWED_ORIGINS`.

---

## 🧠 Sécurité & architecture

*   **Authentification** : `Flask-Login` protège toutes les routes HTTP **et** les connexions/événements Socket.IO (y compris le terminal PTY, l'IA et la diffusion `sys_stats`).
*   **CSRF & Cookies** : `Flask-WTF` (`CSRFProtect`) actif sur tous les formulaires et requêtes POST ; `/logout` est en `POST` uniquement ; cookies `HttpOnly` + `SameSite=Lax` (+ `Secure` en HTTPS).
*   **Protection XSS** : construction DOM via `textContent` dans les templates dynamiques et assainissement `DOMPurify` pour le Markdown généré par Ollama.
*   **Limitation de débit** : `Flask-Limiter` sur `POST /login` (5/min) et `GET /api/domotique/scan` (10/min).
*   **Validation des chemins** : résolution canonique (`os.path.realpath` + `os.path.commonpath`) partagée dans `services/path_utils.py`.
*   **Avertissement** : le terminal web exécute des commandes avec les privilèges de l'utilisateur Linux qui lance l'application — évitez de le faire tourner en `root` si ce n'est pas nécessaire.

---

## 🧪 Développement & tests

```bash
pip install -r requirements-dev.txt
ruff check .
pytest -v
```

---

## 📄 Licence

Distribué sous licence **MIT** — voir le fichier [`LICENSE`](LICENSE).

*Projet maintenu par [divaba101](https://github.com/divaba101).*
