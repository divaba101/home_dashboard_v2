# services/auth_bp.py
from flask import Blueprint, render_template, redirect, url_for, request, flash
from flask_login import login_user, logout_user
from werkzeug.security import check_password_hash
from config_v2 import Config
from app_v2 import User

auth_bp = Blueprint('auth', __name__)

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        password = request.form.get('password', '')
        admin_hash = Config.USERS.get('admin')
        if admin_hash and check_password_hash(admin_hash, password):
            login_user(User('admin'))
            return redirect(url_for('index'))
        flash("Mot de passe incorrect.", "error")
    return render_template('login.html')

@auth_bp.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('auth.login'))