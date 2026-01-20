#!/bin/bash
# Aller dans le dossier du projet
cd "$(dirname "$0")"

# Nom du fichier de log
LOG_FILE="home_dashboard_interface.log"

# Activer l'environnement virtuel
source .venv/bin/activate

# Lancer Streamlit pour qu'il ecoute sur le port 5000
nohup python3 app_v2.py --server.address 0.0.0.0 --server.port 5000  > $LOG_FILE 2>&1 &

echo "🚀 Home dashboard est lancé sur le port 5000"
echo "📄 Les logs sont disponibles dans $LOG_FILE"
echo "PID du processus : $!"  
