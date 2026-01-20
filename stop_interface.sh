#!/bin/bash

# Port défini dans lancer_interface.sh
PORT=5000

echo "🔍 Recherche du processus python3 sur le port $PORT..."

# Récupérer le PID (Process ID) via lsof ou fuser (compatible la plupart des Linux/CasaOS)
PID=$(lsof -t -i:$PORT 2>/dev/null)

# Si lsof n'est pas installé, on tente avec fuser
if [ -z "$PID" ]; then
    PID=$(fuser $PORT/tcp 2>/dev/null | awk '{print $1}')
fi

if [ -n "$PID" ]; then
    echo "🛑 Arrêt du processus (PID: $PID)..."
    kill -9 $PID
    echo "✅ Interface Home dashboard arrêtée avec succès."
else
    echo "⚠️  Aucun processus trouvé sur le port $PORT. L'interface est déjà arrêtée ?"
fi
