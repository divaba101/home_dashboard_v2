# --- Version Finale Consolidée (Ollama) ---
import os
from werkzeug.security import generate_password_hash
import subprocess

class Config:
    SECRET_KEY = "B2Spirit;"
    USERS = {"admin": generate_password_hash("Lrdpfetlm.1")}
    EXPLORER_ROOT = "/media/jack/casaos-data" # Adaptez à votre point de montage
    ALLOWED_LOG_DIRS = ["/var/log/"]

    # --- SUPPRESSION DE LA CONFIGURATION HUGGING FACE ---
    # HF_TOKEN = "votre_token_huggingface_ici"
    # HF_API_URL = "https://api-inference.huggingface.co/models/mistralai/Mistral-7B-Instruct-v0.2"

    # --- NOUVEAU : Configuration pour Ollama (local) ---
    OLLAMA_API_URL = "http://127.0.0.1:11434/api/generate" # URL de base d'Ollama
    OLLAMA_MODEL = "llama3" # Le nom du modèle que vous avez téléchargé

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

    # --- Module Domotique ---
    # Pour identifier tous les appareils domotiques sur votre réseau local,
    # il n'existe pas de méthode universelle, car cela dépend des protocoles utilisés (Zigbee, Z-Wave, Wi-Fi, etc.).
    # Une approche courante consiste à scanner le réseau local pour détecter les appareils connectés.
    # Exemple : utilisation de nmap pour scanner les adresses IP du réseau local.

    # --- Home Assistant (optionnel) ---
    # Configurez ces variables si vous souhaitez intégrer Home Assistant
    HA_URL = "http://localhost:8123"  # URL locale de Home Assistant
    HA_TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiI5OWRhZTQxMWQ2Yzg0Zjk2OGNhMjVlMGUzYWE3NDk5NyIsImlhdCI6MTc2ODc2NTEwOCwiZXhwIjoyMDg0MTI1MTA4fQ.kviu2PBouLplqgFMQPBQeJTbFiFx_F6sZk8cwC7RWR4"  # À générer dans Home Assistant (Profil > Tokens)

    def scan_local_network(subnet="192.168.1.0/24"):
        """
        Scanne le réseau local pour trouver les appareils connectés.
        Nécessite que nmap soit installé sur le système.
        """
        try:
            result = subprocess.check_output(
                ["nmap", "-sn", subnet], universal_newlines=True
            )
            devices = []
            lines = result.split('\n')
            for i, line in enumerate(lines):
                if "Nmap scan report for" in line:
                    ip = line.split()[-1]
                    devices.append(ip)
            return devices
        except Exception as e:
            print(f"Erreur lors du scan réseau : {e}")
            return []

    # Exemple d'utilisation :
    DOMOTIQUE_DEVICES = scan_local_network("192.168.1.0/24")
    # DOMOTIQUE_DEVICES = [
    #     # ... (votre configuration domotique)
    # ]
