import requests
import re

def analyze_logs(logs_text, token, api_url):
    headers = {"Authorization": f"Bearer {token}"}
    prompt = f"Expert Pop!_OS. Analyse et donne commandes de fix CMD: {logs_text[-1000:]}"
    try:
        r = requests.post(api_url, headers=headers, json={"inputs": prompt}, timeout=10)
        result = r.json()
        # Logique de parsing pour extraire CMD:
        ans = result[0]['generated_text'].split(prompt)[-1]
        return re.sub(r'CMD: (.*)', r'<div class="cmd-box"><code>\1</code></div>', ans)
    except Exception as e:
        return f"Erreur IA : {str(e)}"
