from flask import Blueprint, jsonify, request
import nmap
from flask_login import login_required
import requests as pyrequests
from config_v2 import Config

domotique_bp = Blueprint('domotique', __name__)

@domotique_bp.route('/api/domotique/scan')
@login_required
def scan_domotique():
    """API pour scanner le réseau local et retourner les appareils domotiques détectés (affichage propre)."""
    scanner = nmap.PortScanner()
    try:
        subnet = '192.168.1.0/24'  # À adapter si besoin
        # Utilisation d'un scan ping simple pour fiabilité
        scan_result = scanner.scan(hosts=subnet, arguments='-sn')
        hosts = []
        for ip, data in scan_result.get('scan', {}).items():
            hostname = ''
            if 'hostnames' in data and data['hostnames']:
                hostname = data['hostnames'][0].get('name', '')
            state = data.get('status', {}).get('state', '')
            hosts.append({
                'ip': ip,
                'hostname': hostname,
                'state': state
            })
        return jsonify({'devices': hosts, 'count': len(hosts)}), 200
    except Exception as e:
        # Toujours retourner du JSON même en cas d'erreur
        response = jsonify({'error': str(e)})
        response.status_code = 500
        return response

@domotique_bp.route('/api/domotique/ha_devices')
@login_required
def ha_devices():
    """
    Récupère la liste des entités Home Assistant via son API REST locale.
    Nécessite que Home Assistant soit installé et accessible sur le réseau.
    Configurez l'URL et le token dans config_v2.py (voir ci-dessous).
    """
    HA_URL = getattr(Config, 'HA_URL', 'http://localhost:8123')
    HA_TOKEN = getattr(Config, 'HA_TOKEN', 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiI5OWRhZTQxMWQ2Yzg0Zjk2OGNhMjVlMGUzYWE3NDk5NyIsImlhdCI6MTc2ODc2NTEwOCwiZXhwIjoyMDg0MTI1MTA4fQ.kviu2PBouLplqgFMQPBQeJTbFiFx_F6sZk8cwC7RWR4')
    try:
        headers = {'Authorization': f'Bearer {HA_TOKEN}', 'Content-Type': 'application/json'}
        resp = pyrequests.get(f'{HA_URL}/api/states', headers=headers, timeout=5)
        if resp.status_code == 200:
            entities = resp.json()
            # On filtre les entités domotiques courantes (light, switch, sensor, etc.)
            filtered = [e for e in entities if e['entity_id'].split('.')[0] in ['light','switch','sensor','climate','media_player','cover']]
            return jsonify({'devices': filtered, 'count': len(filtered)})
        elif resp.status_code == 401:
            return jsonify({'error': 'Authentification Home Assistant invalide (401). Vérifiez le token dans config_v2.py.'}), 401
        else:
            return jsonify({'error': f'Erreur Home Assistant: {resp.status_code}'}), 502
    except Exception as e:
        return jsonify({'error': str(e)}), 500
