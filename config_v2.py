# --- Version Finale Consolidée (Ollama) ---
import os
from werkzeug.security import generate_password_hash
from dotenv import load_dotenv

# On charge les variables d'environnement ICI, au tout début !
load_dotenv()

class Config:
    # Sécurité : On récupère les secrets depuis les variables d'environnement
    SECRET_KEY = os.environ.get("SECRET_KEY", "Dev_Secret_Key_Change_Me")
    # Par défaut : admin / admin (si non configuré)
    ADMIN_PWD = os.environ.get("ADMIN_PASSWORD", "admin")
    USERS = {"admin": generate_password_hash(ADMIN_PWD)}
    
    EXPLORER_ROOT = os.environ.get("EXPLORER_ROOT", "/media/jack/casaos-data")
    ALLOWED_LOG_DIRS = [os.environ.get("LOG_DIR", "/var/log/")]
    LOCAL_SUBNET = os.environ.get("LOCAL_SUBNET", "192.168.1.0/24")

    # Configuration pour Flask-Limiter (corrige le UserWarning)
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")

    # --- SUPPRESSION DE LA CONFIGURATION HUGGING FACE ---
    # HF_TOKEN = "votre_token_huggingface_ici"
    # HF_API_URL = "https://api-inference.huggingface.co/models/mistralai/Mistral-7B-Instruct-v0.2"

    # --- NOUVEAU : Configuration pour Ollama (local) ---
    OLLAMA_API_URL = os.environ.get("OLLAMA_API_URL", "http://127.0.0.1:11434/api/generate")
    OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3")

    # --- Mapping pour accès externe ---
    # Format: {port_interne: {"host": "domaine.ext", "port": port_externe}}
    EXTERNAL_PORT_MAPPING = {
         5000: {"host": "fellous-dalayrac.freeboxos.fr", "port": 25000},
         2342: {"host": "fellous-dalayrac.freeboxos.fr", "port": 22342},
         8185: {"host": "fellous-dalayrac.freeboxos.fr", "port": 18185},
         8188: {"host": "fellous-dalayrac.freeboxos.fr", "port": 18188},
         8000: {"host": "fellous-dalayrac.freeboxos.fr", "port": 18000},
         5500: {"host": "fellous-dalayrac.freeboxos.fr", "port": 25500}
    }

    # --- Home Assistant (optionnel) ---
    HA_URL = os.environ.get("HA_URL", "http://localhost:8123")
    HA_TOKEN = os.environ.get("HA_TOKEN", "")

    # Liste statique ou vide par défaut (le scan dynamique doit se faire via le service, pas la config)
    DOMOTIQUE_DEVICES = []
