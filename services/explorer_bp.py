"""Blueprint de l'explorateur de fichiers (/explorer, /download, /upload)."""

from __future__ import annotations

import logging
import os
from datetime import datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import login_required
from werkzeug.utils import secure_filename

from services.path_utils import format_file_size, resolve_within_base

logger = logging.getLogger(__name__)
explorer_bp = Blueprint("explorer", __name__)


def _get_explorer_root() -> str | None:
    """Retourne le chemin canonique d'EXPLORER_ROOT s'il existe et est un dossier."""
    raw_root = current_app.config.get("EXPLORER_ROOT", "")
    if not raw_root:
        return None
    real_root = os.path.realpath(raw_root)
    return real_root if os.path.isdir(real_root) else None


@explorer_bp.route("/explorer")
@login_required
def explorer():
    """Affiche le contenu du dossier autorisé (EXPLORER_ROOT et sous-dossiers)."""
    configured_root = current_app.config.get("EXPLORER_ROOT", "")
    base_path = _get_explorer_root()
    if base_path is None:
        flash(
            f"Le dossier racine configuré ({configured_root}) est introuvable ou inaccessible. "
            "Vérifiez EXPLORER_ROOT dans votre fichier .env.",
            "error",
        )
        return render_template(
            "explorer_v2.html",
            files=[],
            current_path=configured_root,
            parent_path=None,
            root_missing=True,
        )

    req_path = request.args.get("path")
    if req_path:
        abs_path = resolve_within_base(base_path, req_path)
        if abs_path is None:
            flash("Accès refusé : le chemin demandé est hors de la racine autorisée.", "error")
            abs_path = base_path
        elif not os.path.isdir(abs_path):
            flash("Le dossier demandé n'existe pas ou n'est pas un répertoire.", "error")
            abs_path = base_path
    else:
        abs_path = base_path

    files: list[dict[str, object]] = []
    skipped_entries = 0
    try:
        with os.scandir(abs_path) as it:
            for entry in it:
                if entry.name.startswith("."):
                    continue
                try:
                    # Ne pas suivre aveuglément les symlinks : vérifier d'abord leur cible
                    lstat = entry.stat(follow_symlinks=False)
                    if entry.is_symlink():
                        resolved_entry = resolve_within_base(base_path, entry.path)
                        if resolved_entry is None or not os.path.exists(resolved_entry):
                            skipped_entries += 1
                            continue
                        target_stat = os.stat(resolved_entry)
                        is_dir = os.path.isdir(resolved_entry)
                        entry_size = 0 if is_dir else target_stat.st_size
                        mtime = target_stat.st_mtime
                        entry_path = resolved_entry
                    else:
                        is_dir = entry.is_dir(follow_symlinks=False)
                        entry_size = 0 if is_dir else lstat.st_size
                        mtime = lstat.st_mtime
                        entry_path = entry.path

                    files.append(
                        {
                            "name": entry.name,
                            "is_dir": is_dir,
                            "path": entry_path,
                            "size": entry_size,
                            "size_display": "-" if is_dir else format_file_size(entry_size),
                            "mtime": mtime,
                            "mtime_display": datetime.fromtimestamp(mtime).strftime(
                                "%d/%m/%Y %H:%M"
                            ),
                        }
                    )
                except OSError:
                    skipped_entries += 1
                    continue
    except PermissionError:
        flash(f"Permission refusée pour lire le dossier : {abs_path}", "error")
    except OSError as exc:
        logger.warning("Erreur de lecture du dossier %s : %s", abs_path, exc)
        flash("Impossible de lire le contenu de ce dossier.", "error")

    if skipped_entries:
        flash(
            f"{skipped_entries} élément(s) ignoré(s) (liens symboliques cassés/externes ou illisibles).",
            "warning",
        )

    files.sort(key=lambda item: (not item["is_dir"], str(item["name"]).lower()))

    parent_path: str | None = None
    if abs_path != base_path:
        candidate_parent = os.path.dirname(abs_path)
        parent_path = resolve_within_base(base_path, candidate_parent)

    return render_template(
        "explorer_v2.html",
        files=files,
        current_path=abs_path,
        parent_path=parent_path,
        root_missing=False,
    )


@explorer_bp.route("/download")
@login_required
def download_file():
    """Télécharge un fichier régulier strictement contenu dans EXPLORER_ROOT."""
    base_path = _get_explorer_root()
    if base_path is None:
        abort(404, "Le dossier racine configuré est introuvable.")

    req_path = request.args.get("path")
    if not req_path:
        abort(400, "Chemin du fichier manquant.")

    real_path = resolve_within_base(base_path, req_path)
    if real_path is None:
        abort(403, "Accès non autorisé.")

    if os.path.isdir(real_path):
        abort(403, "Impossible de télécharger un répertoire.")

    if not os.path.isfile(real_path):
        abort(404, "Le fichier n'existe pas.")

    return send_file(real_path, as_attachment=True, download_name=os.path.basename(real_path))


@explorer_bp.route("/upload", methods=["POST"])
@login_required
def upload():
    """Upload unique et sécurisé dans un répertoire contenu dans EXPLORER_ROOT."""
    base_path = _get_explorer_root()
    if base_path is None:
        flash("Le dossier racine configuré est introuvable.", "error")
        return redirect(url_for("explorer.explorer"))

    raw_dir = request.form.get("path") or base_path
    target_dir = resolve_within_base(base_path, raw_dir)
    if target_dir is None:
        abort(403, "Chemin de destination non autorisé.")

    if not os.path.isdir(target_dir):
        flash("Le dossier de destination n'existe pas.", "error")
        return redirect(url_for("explorer.explorer"))

    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        flash("Aucun fichier sélectionné.", "error")
        return redirect(url_for("explorer.explorer", path=target_dir))

    filename = secure_filename(uploaded.filename)
    if not filename:
        flash("Nom de fichier invalide après assainissement.", "error")
        return redirect(url_for("explorer.explorer", path=target_dir))

    raw_dest = os.path.join(target_dir, filename)
    if os.path.islink(raw_dest):
        abort(403, "Impossible d'écraser un lien symbolique.")

    dest_path = resolve_within_base(base_path, raw_dest)
    if dest_path is None or os.path.dirname(dest_path) != target_dir:
        abort(403, "Chemin de fichier non autorisé.")

    overwrite = request.form.get("overwrite") in {"1", "true", "on", "yes"}
    if os.path.exists(dest_path) and not overwrite:
        flash(
            f"Le fichier '{filename}' existe déjà. Cochez « Remplacer si existant » pour l'écraser.",
            "warning",
        )
        return redirect(url_for("explorer.explorer", path=target_dir))

    try:
        uploaded.save(dest_path)
        flash(f"Fichier '{filename}' uploadé avec succès.", "success")
    except OSError as exc:
        logger.warning("Échec de l'upload vers %s : %s", dest_path, exc)
        flash("Erreur lors de l'enregistrement du fichier.", "error")

    return redirect(url_for("explorer.explorer", path=target_dir))
