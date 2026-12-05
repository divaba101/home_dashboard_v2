"""Modèles utilisateur pour Flask-Login."""

from flask_login import UserMixin


class User(UserMixin):
    """Représente un utilisateur authentifié du tableau de bord."""

    def __init__(self, user_id: str) -> None:
        self.id = user_id
