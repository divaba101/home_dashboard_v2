"""Point d'entrée WSGI pour Gunicorn (worker gthread unique)."""

from app_v2 import create_app

app = create_app()
