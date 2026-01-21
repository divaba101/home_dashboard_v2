# 🚀 Home Dashboard v2

> **Le tableau de bord ultime pour ton serveur maison.**  
> *Monitore, explore et contrôle ton infra comme un pro.* 🕵️‍♂️💻

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?style=for-the-badge&logo=python)
![Flask](https://img.shields.io/badge/Flask-2.0%2B-green?style=for-the-badge&logo=flask)
![Hacker](https://img.shields.io/badge/Vibe-Cyberpunk-purple?style=for-the-badge)

## 🌟 C'est quoi ce truc ?

C'est une interface web centralisée pour gérer ton serveur Linux (Raspberry Pi, CasaOS, Ubuntu Server...). Fini les 15 onglets ouverts !

### 🔥 Fonctionnalités Killer :
*   **📊 Monitoring Temps Réel** : CPU, RAM, Disque (ça bouge tout seul grâce aux WebSockets).
*   **📂 Explorateur de Fichiers** : Navigue, upload et télécharge tes fichiers sans passer par FileZilla.
*   **🤖 IA Doctor** : Tes logs Linux sont incompréhensibles ? L'IA (Ollama local) les analyse et te dit comment réparer !
*   **🏠 Domotique** : Scan ton réseau et contrôle tes appareils (compatible Home Assistant).
*   **💻 Terminal Web** : Lance des commandes SSH directement depuis ton navigateur.

---

## 🛠️ Installation (En mode Speedrun)

### 1. Prérequis
Il te faut **Python 3** et **pip**. Si tu veux l'IA, installe [Ollama](https://ollama.com/).

### 2. Clone & Setup
```bash
# Clone le repo (si ce n'est pas déjà fait)
git clone https://github.com/ton-pseudo/home_dashboard_v2.git
cd home_dashboard_v2

# Crée un environnement virtuel (c'est plus propre !)
python3 -m venv .venv
source .venv/bin/activate  # Sur Windows : .venv\Scripts\activate

# Installe les dépendances
pip install -r requirements.txt
```

### 3. Configuration (La partie Sécurité 🔐)
Ne laisse jamais tes mots de passe dans le code !

1.  Copie le fichier d'exemple :
    ```bash
    cp .env.example .env
    ```
2.  Modifie `.env` avec tes infos (Mot de passe admin, Token Home Assistant, etc.).

---

## 🚀 Lancement

Lance le script magique :
```bash
./lancer_interface.sh
```

Ou manuellement :
```bash
python3 app_v2.py
```

👉 Ouvre ton navigateur sur : `http://localhost:5000`

---

## 🧠 Comment ça marche ? (Pour les curieux)

*   **Backend** : Flask gère les routes HTTP.
*   **Temps Réel** : `Flask-SocketIO` crée un tunnel permanent entre le serveur et ton navigateur pour envoyer les stats CPU sans recharger la page.
*   **IA** : On envoie le texte des logs à l'API locale d'Ollama (Llama 3) qui nous répond en streaming (mot par mot, comme dans les films).
*   **Sécurité** : `Flask-Login` gère ta session et `Werkzeug` hash ton mot de passe.

## ⚠️ Disclaimer

Ce projet est puissant. **Ne l'expose pas directement sur Internet** sans un VPN ou un Reverse Proxy sécurisé (Nginx + SSL). L'accès au terminal est root-equivalent si tu te connectes en root !

---

**Happy Hacking !** 👾

*Projet maintenu par [Ton Nom]*