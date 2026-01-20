import psutil
import requests
from bs4 import BeautifulSoup
import logging
from flask import Blueprint
import nmap

monitor_bp = Blueprint('monitor', __name__)

# Vous pouvez ajouter ici des routes Flask si besoin, par exemple :
# @monitor_bp.route('/api/monitor/ping')
# def ping():
#     return 'pong'

# Configuration du logging
logging.basicConfig(level=logging.INFO)

def get_web_title(port):
    """Récupère le titre <title> d'une page web locale sur un port donné."""
    try:
        url = f"http://127.0.0.1:{port}"
        response = requests.get(url, timeout=0.3)
        response.raise_for_status()  # Lève une exception pour les codes 4xx/5xx
        
        soup = BeautifulSoup(response.text, 'html.parser')
        title = soup.title.string if soup.title and soup.title.string else None
        return title.strip() if title else None
    except requests.RequestException as e:
        # logging.info(f"Pas de service web sur le port {port} ou erreur: {e}")
        return None
    except Exception as e:
        # logging.error(f"Erreur inattendue en scannant le port {port}: {e}")
        return None

def scan_active_services(external=False, external_host=None):
    """Scanne les ports en écoute et identifie les services actifs. Si external=True, adapte les URLs selon le mapping."""
    from config_v2 import Config
    services = []
    ignored_ports = {5000, 22}
    mapping = Config.EXTERNAL_PORT_MAPPING

    for conn in psutil.net_connections(kind='inet'):
        # Correction : laddr peut être un tuple, donc on accède à l'index 1 pour le port
        if conn.status == 'LISTEN' and hasattr(conn, 'laddr') and len(conn.laddr) > 1:
            port = conn.laddr[1]
            if port in ignored_ports:
                continue
            try:
                process_name = psutil.Process(conn.pid).name().capitalize() if conn.pid else "N/A"
                web_title = get_web_title(port)
                title = web_title or process_name

                if external and port in mapping:
                    ext = mapping[port]
                    url = f"http://{ext['host']}:{ext['port']}"
                else:
                    url = f"http://127.0.0.1:{port}"

                services.append({
                    "title": title,
                    "port": port,
                    "url": url
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    return list({s['port']: s for s in services}.values())

def get_sys_stats():
    """Retourne les statistiques d'utilisation CPU, RAM et Disque."""
    return {
        'cpu': psutil.cpu_percent(),
        'ram': psutil.virtual_memory().percent,
        'disk': psutil.disk_usage('/').percent
    }

@monitor_bp.route('/api/monitor/scan')
def api_scan_network():
    """API pour scanner le réseau local et retourner les appareils détectés (via python-nmap)."""
    scanner = nmap.PortScanner()
    try:
        # Adapter le subnet à votre réseau local si besoin
        subnet = '192.168.1.0/24'
        scan_result = scanner.scan(hosts=subnet, arguments='-sn')
        hosts = [h for h in scan_result['scan']]
        return {"devices": hosts, "count": len(hosts)}
    except Exception as e:
        return {"error": str(e)}, 500
