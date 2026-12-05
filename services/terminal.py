"""Gestionnaire thread-safe de sessions de terminal interactif (PTY POSIX)."""

from __future__ import annotations

import codecs
import logging
import os
import shutil
import signal
import struct
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

try:
    import fcntl
    import pty
    import termios

    POSIX_PTY_AVAILABLE = True
except ImportError:  # Windows / plateformes non-POSIX
    fcntl = None  # type: ignore[assignment]
    pty = None  # type: ignore[assignment]
    termios = None  # type: ignore[assignment]
    POSIX_PTY_AVAILABLE = False

logger = logging.getLogger(__name__)

MIN_TERM_DIM = 1
MAX_TERM_DIM = 500


def _clamp_dim(value: object, default: int) -> int:
    try:
        parsed = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(MIN_TERM_DIM, min(MAX_TERM_DIM, parsed))


def _resolve_shell() -> str:
    """Sélectionne un shell exécutable valide."""
    candidates = [os.environ.get("SHELL", ""), "/bin/bash", "/bin/sh"]
    for candidate in candidates:
        if not candidate:
            continue
        if os.path.isabs(candidate) and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    raise RuntimeError("Aucun shell exécutable trouvé sur ce système.")


def _apply_winsize(fd: int, rows: int, cols: int) -> None:
    if not POSIX_PTY_AVAILABLE:
        return
    winsize = struct.pack("HHHH", rows, cols, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)


@dataclass
class TerminalSession:
    """Représente un shell PTY actif et son verrou de cycle de vie."""

    sid: str
    master_fd: int
    proc: subprocess.Popen[bytes]
    lock: threading.Lock = field(default_factory=threading.Lock)
    closed: bool = False


class TerminalManager:
    """Gère la création, l'I/O, le redimensionnement et le nettoyage propre des PTYs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, TerminalSession] = {}

    def has_session(self, sid: str) -> bool:
        with self._lock:
            return sid in self._sessions

    def active_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def start_session(
        self,
        sid: str,
        on_output: Callable[[str, str], None],
        *,
        rows: int = 24,
        cols: int = 80,
        shell_override: str | None = None,
        on_exit: Callable[[str], None] | None = None,
    ) -> bool:
        """Démarre une session PTY pour ``sid`` si elle n'existe pas déjà.

        Retourne ``True`` si une nouvelle session a été démarrée, ``False`` si déjà active.
        """
        if not POSIX_PTY_AVAILABLE:
            raise RuntimeError(
                "Le terminal web PTY nécessite un système Linux/POSIX (non supporté sous Windows)."
            )

        with self._lock:
            if sid in self._sessions:
                return False

        safe_rows = _clamp_dim(rows, 24)
        safe_cols = _clamp_dim(cols, 80)
        shell = shell_override or _resolve_shell()

        master_fd, slave_fd = pty.openpty()
        proc: subprocess.Popen[bytes] | None = None
        try:
            _apply_winsize(slave_fd, safe_rows, safe_cols)
            env = os.environ.copy()
            env["TERM"] = "xterm-256color"
            env["COLORTERM"] = "truecolor"

            cmd = [shell, "-l"] if os.path.basename(shell) in {"bash", "zsh"} else [shell]
            proc = subprocess.Popen(  # noqa: S603
                cmd,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                start_new_session=True,
                close_fds=True,
                env=env,
            )
        except Exception:
            try:
                os.close(master_fd)
            except OSError:
                pass
            raise
        finally:
            try:
                os.close(slave_fd)
            except OSError:
                pass

        session = TerminalSession(sid=sid, master_fd=master_fd, proc=proc)
        with self._lock:
            if sid in self._sessions:
                # Course concurrente : une autre session vient d'être créée pour le même sid
                self._teardown_session(session)
                return False
            self._sessions[sid] = session

        reader = threading.Thread(
            target=self._read_loop,
            args=(session, on_output, on_exit),
            name=f"pty-reader-{sid[:8]}",
            daemon=True,
        )
        reader.start()
        return True

    def write(self, sid: str, data: str) -> bool:
        """Écrit des données UTF-8 dans le PTY associé à ``sid``."""
        with self._lock:
            session = self._sessions.get(sid)
        if session is None:
            return False

        encoded = data.encode("utf-8", errors="replace")
        with session.lock:
            if session.closed:
                return False
            try:
                os.write(session.master_fd, encoded)
                return True
            except OSError:
                return False

    def resize(self, sid: str, rows: object, cols: object) -> bool:
        """Met à jour la taille logique (TIOCSWINSZ) du PTY et notifie le shell."""
        with self._lock:
            session = self._sessions.get(sid)
        if session is None:
            return False

        safe_rows = _clamp_dim(rows, 24)
        safe_cols = _clamp_dim(cols, 80)
        with session.lock:
            if session.closed:
                return False
            try:
                _apply_winsize(session.master_fd, safe_rows, safe_cols)
                if session.proc.poll() is None:
                    try:
                        os.killpg(session.proc.pid, signal.SIGWINCH)
                    except ProcessLookupError:
                        pass
                return True
            except OSError:
                return False

    def close_session(self, sid: str) -> None:
        """Ferme le descripteur PTY et termine/récolte le processus enfant de manière idempotente."""
        with self._lock:
            session = self._sessions.pop(sid, None)
        if session is not None:
            self._teardown_session(session)

    def close_all(self) -> None:
        """Ferme proprement toutes les sessions actives (arrêt du serveur)."""
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            self._teardown_session(session)

    def _teardown_session(self, session: TerminalSession) -> None:
        with session.lock:
            if session.closed:
                return
            session.closed = True
            fd = session.master_fd
            proc = session.proc
            try:
                os.close(fd)
            except OSError:
                pass

        # En dehors du lock de session pour ne pas bloquer d'autres appels pendant wait()
        if proc.poll() is None:
            self._signal_process_group(proc, signal.SIGHUP)
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                self._signal_process_group(proc, signal.SIGTERM)
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    self._signal_process_group(proc, signal.SIGKILL)
                    try:
                        proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        logger.warning("Impossible de récolter le processus PTY pid=%s", proc.pid)

    @staticmethod
    def _signal_process_group(proc: subprocess.Popen[bytes], sig: signal.Signals) -> None:
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            pass
        except PermissionError:
            try:
                proc.send_signal(sig)
            except ProcessLookupError:
                pass

    def _read_loop(
        self,
        session: TerminalSession,
        on_output: Callable[[str, str], None],
        on_exit: Callable[[str], None] | None,
    ) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        try:
            while True:
                try:
                    chunk = os.read(session.master_fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                text = decoder.decode(chunk, final=False)
                if text:
                    on_output(session.sid, text)
            tail = decoder.decode(b"", final=True)
            if tail:
                on_output(session.sid, tail)
        finally:
            self.close_session(session.sid)
            if on_exit is not None:
                try:
                    on_exit(session.sid)
                except Exception:
                    logger.debug("Erreur lors du callback on_exit du terminal.", exc_info=True)
