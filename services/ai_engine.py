import requests
import json
from config_v2 import Config

def analyze_logs_stream(logs_text):
    """
    Envoie les logs à Ollama et retourne un générateur pour le streaming.
    """
    prompt = f"Expert Linux. Analyse ces logs et propose une solution :\n\n{logs_text[-2000:]}"
    payload = {
        "model": Config.OLLAMA_MODEL,
        "prompt": prompt,
        "stream": True
    }
    
    try:
        # Timeout augmenté (300s) pour laisser le temps au modèle de se charger en RAM/VRAM
        with requests.post(Config.OLLAMA_API_URL, json=payload, stream=True, timeout=300) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line:
                    chunk = json.loads(line)
                    yield chunk.get('response', '')
    except Exception as e:
        yield f"Erreur IA : {str(e)}"
