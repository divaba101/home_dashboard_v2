import os
from flask import Blueprint, render_template, request, redirect, url_for, flash
from werkzeug.utils import secure_filename
from flask_login import login_required
from config_v2 import Config

explorer_bp = Blueprint('explorer', __name__)

@explorer_bp.route('/explorer')
@login_required
def explorer():
    """
    Affiche le contenu du dossier configuré (EXPLORER_ROOT).
    Permet la navigation dans les sous-dossiers.
    """
    base_path = os.path.abspath(Config.EXPLORER_ROOT)
    
    # Si le dossier racine n'existe pas, on fallback sur le dossier courant pour éviter une liste vide
    if not os.path.exists(base_path):
        flash(f"Le dossier racine configuré ({base_path}) est introuvable. Affichage du dossier de l'application.", "warning")
        base_path = os.getcwd()

    # Récupérer le chemin demandé ou utiliser la racine par défaut
    req_path = request.args.get('path', base_path)
    
    # Sécurisation du chemin : on s'assure qu'il est absolu et commence par la racine autorisée
    abs_path = os.path.abspath(req_path)
    if not abs_path.startswith(base_path):
        abs_path = base_path
        
    # Vérifier si le chemin existe
    if not os.path.exists(abs_path):
        flash("Le chemin demandé n'existe pas.", "error")
        abs_path = base_path

    files = []
    try:
        with os.scandir(abs_path) as it:
            for entry in it:
                # Masquer les fichiers cachés (commençant par un point)
                if not entry.name.startswith('.'):
                    files.append({
                        'name': entry.name,
                        'is_dir': entry.is_dir(),
                        'path': entry.path,
                        'size': entry.stat().st_size if not entry.is_dir() else 0,
                        'mtime': entry.stat().st_mtime
                    })
    except PermissionError:
        flash(f"Permission refusée pour lire le dossier : {abs_path}", "error")
    except Exception as e:
        flash(f"Erreur lors de la lecture du dossier : {e}", "error")

    if not files:
        flash(f"Aucun fichier visible dans : {abs_path} (Vérifiez les logs terminal)", "warning")

    # Tri : Dossiers d'abord, puis par ordre alphabétique
    files.sort(key=lambda x: (not x['is_dir'], x['name'].lower()))
    
    # Gestion du lien parent (remonter d'un niveau)
    parent_path = os.path.dirname(abs_path)
    # Si le parent est au-dessus de la racine autorisée, on ne l'affiche pas
    if not parent_path.startswith(base_path):
        parent_path = None

    return render_template('explorer_v2.html', 
                           files=files, 
                           current_path=abs_path, 
                           parent_path=parent_path)

@explorer_bp.route('/upload', methods=['POST'])
@login_required
def upload():
    """
    Gère l'upload de fichiers dans le dossier courant.
    """
    if 'file' not in request.files:
        flash('Aucun fichier sélectionné', 'error')
        return redirect(request.referrer)
    
    file = request.files['file']
    if file.filename == '':
        flash('Aucun fichier sélectionné', 'error')
        return redirect(request.referrer)
        
    current_path = request.form.get('current_path', Config.EXPLORER_ROOT)
    
    try:
        filename = secure_filename(file.filename)
        file.save(os.path.join(current_path, filename))
        flash(f'Fichier {filename} uploadé avec succès', 'success')
    except Exception as e:
        flash(f'Erreur lors de l\'upload : {e}', 'error')
        
    return redirect(url_for('explorer.explorer', path=current_path))