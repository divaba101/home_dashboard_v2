#!/bin/bash
# Aller dans le dossier du projet
cd "$(dirname "$0")"

# Nom du fichier de log
LOG_FILE="home_dashboard_interface.log"

# Activer l'environnement virtuel
source .venv/bin/activate

# Lancer l'application Flask (la configuration IP/Port est dans app_v2.py)
nohup python3 app_v2.py > $LOG_FILE 2>&1 &

echo "🚀 Home dashboard est lancé sur le port 5000"
echo "📄 Les logs sont disponibles dans $LOG_FILE"
echo "PID du processus : $!"  
