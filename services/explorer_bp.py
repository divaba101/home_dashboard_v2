# services/explorer_bp.py
from flask import Blueprint, render_template, request, abort, flash, redirect, url_for
import os
from config_v2 import Config

explorer_bp = Blueprint('explorer', __name__)

@explorer_bp.route('/explorer')
def explorer():
    # ... (code existant de la route /explorer)

@explorer_bp.route('/upload', methods=['POST'])
def upload_file():
    base_path = os.path.abspath(Config.EXPLORER_ROOT)
    upload_path = request.form.get('path', base_path)
    
    if not os.path.abspath(upload_path).startswith(base_path) or not os.path.isdir(upload_path):
        flash("Tentative d'upload dans un dossier non autorisé.", "error")
        return redirect(url_for('explorer'))

    if 'file' not in request.files or request.files['file'].filename == '':
        flash("Aucun fichier sélectionné.", "error")
        return redirect(url_for('explorer', path=upload_path))

    file = request.files['file']
    filename = secure_filename(file.filename or "")
    if not filename:
        flash("Nom de fichier invalide.", "error")
        return redirect(url_for('explorer', path=upload_path))
    
    try:
        file.save(os.path.join(upload_path, filename))
        flash(f"Le fichier '{filename}' a été uploadé avec succès !", "success")
    except Exception as e:
        flash(f"Erreur lors de l'upload du fichier : {e}", "error")
        
    return redirect(url_for('explorer', path=upload_path))