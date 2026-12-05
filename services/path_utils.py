"""Utilitaires partagés pour la validation de chemins, URLs et lecture bornée de logs."""

from __future__ import annotations

import os
from collections.abc import Iterable
from urllib.parse import urlsplit


def resolve_within_base(base_dir: str, candidate: str | None) -> str | None:
    """Résout ``candidate`` (symlinks inclus) et vérifie qu'il reste dans ``base_dir``.

    Utilise ``os.path.realpath`` + ``os.path.commonpath`` afin d'empêcher :
    - les contournements par préfixe de dossier frère (ex. ``/var/log-secret`` vs ``/var/log``) ;
    - les évasions via liens symboliques ou ``..``.

    Retourne le chemin canonique si autorisé, sinon ``None``.
    """
    if not base_dir or not candidate or "\x00" in candidate or "\x00" in base_dir:
        return None
    try:
        real_base = os.path.realpath(base_dir)
        joined = candidate if os.path.isabs(candidate) else os.path.join(real_base, candidate)
        real_target = os.path.realpath(joined)
        if os.path.commonpath([real_base, real_target]) != real_base:
            return None
        return real_target
    except (OSError, ValueError, RuntimeError):
        return None


def resolve_within_any(allowed_dirs: Iterable[str], candidate: str | None) -> str | None:
    """Résout ``candidate`` dans le premier répertoire autorisé qui le contient."""
    for base_dir in allowed_dirs:
        resolved = resolve_within_base(base_dir, candidate)
        if resolved is not None:
            return resolved
    return None


def is_safe_next_url(target: str | None) -> bool:
    """Vérifie qu'une URL de redirection ``next`` est strictement relative et même origine."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return False
    parts = urlsplit(target)
    return not parts.scheme and not parts.netloc


def tail_lines(
    file_path: str,
    max_lines: int = 100,
    *,
    chunk_size: int = 8192,
    max_bytes: int = 2 * 1024 * 1024,
) -> list[str]:
    """Lit les ``max_lines`` dernières lignes d'un fichier sans le charger en entier en RAM.

    Parcourt le fichier depuis la fin par blocs de ``chunk_size`` octets et s'arrête
    dès que ``max_lines`` lignes ont été collectées ou que ``max_bytes`` ont été lus.
    """
    if max_lines <= 0:
        return []

    chunks: list[bytes] = []
    bytes_read = 0
    newline_count = 0

    with open(file_path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        position = handle.tell()

        while position > 0 and bytes_read < max_bytes:
            step = min(chunk_size, position, max_bytes - bytes_read)
            position -= step
            handle.seek(position)
            block = handle.read(step)
            if not block:
                break
            chunks.append(block)
            bytes_read += len(block)
            newline_count += block.count(b"\n")
            if newline_count > max_lines:
                break

    data = b"".join(reversed(chunks))
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines(keepends=True)

    # Si l'on s'est arrêté au plafond max_bytes au milieu d'une ligne, retirer le fragment initial
    if position > 0 and len(lines) > 1 and newline_count <= max_lines:
        lines = lines[1:]
    if len(lines) > max_lines:
        lines = lines[-max_lines:]

    return lines


def list_log_files(allowed_dirs: Iterable[str], limit: int = 50) -> list[str]:
    """Liste les fichiers réguliers lisibles (non compressés) à la racine des dossiers de logs."""
    found: list[str] = []
    skip_suffixes = (".gz", ".xz", ".bz2", ".zst", ".zip", ".journal")

    for raw_dir in allowed_dirs:
        real_dir = os.path.realpath(raw_dir)
        if not os.path.isdir(real_dir):
            continue
        try:
            with os.scandir(real_dir) as entries:
                for entry in entries:
                    if len(found) >= limit:
                        return sorted(found)
                    if entry.name.startswith(".") or entry.name.endswith(skip_suffixes):
                        continue
                    try:
                        resolved = resolve_within_base(real_dir, entry.path)
                        if resolved and os.path.isfile(resolved) and os.access(resolved, os.R_OK):
                            found.append(resolved)
                    except OSError:
                        continue
        except OSError:
            continue

    return sorted(found)


def format_file_size(num_bytes: int) -> str:
    """Formate une taille en octets pour l'affichage humain (unités françaises)."""
    size = float(max(0, num_bytes))
    for unit in ("o", "Ko", "Mo", "Go", "To"):
        if size < 1024.0 or unit == "To":
            return f"{int(size)} {unit}" if unit == "o" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{int(num_bytes)} o"
