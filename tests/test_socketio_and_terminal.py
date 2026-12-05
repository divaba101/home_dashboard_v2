"""Tests de sécurité Socket.IO et du cycle de vie PTY (anti-zombies, UTF-8, resize)."""

from __future__ import annotations

import os
import time
from unittest.mock import patch

from services.extensions import socketio
from services.terminal import TerminalManager
from tests.conftest import TEST_PASSWORD


def test_socketio_rejects_unauthenticated_client(app):
    sio_client = socketio.test_client(app)
    assert sio_client.is_connected() is False


def test_socketio_allows_authenticated_client_and_ignores_spoofed_sid(app):
    http_client_a = app.test_client()
    assert http_client_a.post("/login", data={"password": TEST_PASSWORD}).status_code == 302
    sio_a = socketio.test_client(app, flask_test_client=http_client_a)
    assert sio_a.is_connected() is True

    http_client_b = app.test_client()
    assert http_client_b.post("/login", data={"password": TEST_PASSWORD}).status_code == 302
    sio_b = socketio.test_client(app, flask_test_client=http_client_b)
    assert sio_b.is_connected() is True

    try:
        # Vider d'éventuels messages initiaux
        sio_a.get_received()
        sio_b.get_received()

        with patch("app_v2.stream_log_analysis", return_value=iter(["diagnostique ok"])):
            # Le client A tente d'envoyer le sid du client B
            sio_a.emit("analyze_logs", {"logs": "ERROR test", "sid": sio_b.eio_sid})

        recv_a = sio_a.get_received()
        recv_b = sio_b.get_received()

        assert any(
            evt["name"] == "ai_chunk" and evt["args"][0]["chunk"] == "diagnostique ok"
            for evt in recv_a
        )
        assert any(evt["name"] == "ai_stream_end" for evt in recv_a)
        assert not any(evt["name"] in {"ai_chunk", "ai_stream_end"} for evt in recv_b)
    finally:
        sio_a.disconnect()
        sio_b.disconnect()


def test_socketio_t_in_ignores_malformed_payload(app):
    http_client = app.test_client()
    http_client.post("/login", data={"password": TEST_PASSWORD})
    sio = socketio.test_client(app, flask_test_client=http_client)
    assert sio.is_connected() is True
    try:
        sio.emit("t_in", "not-a-dict")
        sio.emit("t_in", {"wrong_key": 123})
        sio.emit("t_resize", "invalid")
    finally:
        sio.disconnect()


def test_terminal_manager_io_utf8_resize_and_no_zombies():
    manager = TerminalManager()
    outputs: list[str] = []
    exited: list[str] = []

    started = manager.start_session(
        "sess-1",
        on_output=lambda _sid, text: outputs.append(text),
        on_exit=lambda sid: exited.append(sid),
        rows=30,
        cols=100,
        shell_override="/bin/sh",
    )
    assert started is True
    assert manager.has_session("sess-1") is True

    # Double démarrage pour le même sid ignoré
    assert (
        manager.start_session("sess-1", on_output=lambda *_: None, shell_override="/bin/sh")
        is False
    )

    session = manager._sessions["sess-1"]
    pid = session.proc.pid
    fd = session.master_fd

    assert manager.resize("sess-1", 40, 120) is True
    assert manager.write("sess-1", "echo HELLO_ÉÀÇ_OK\n") is True

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and "HELLO_ÉÀÇ_OK" not in "".join(outputs):
        time.sleep(0.05)
    assert "HELLO_ÉÀÇ_OK" in "".join(outputs)

    # Déconnexion -> fermeture FD + récolte du processus enfant (pas de zombie)
    manager.close_session("sess-1")
    # Fermeture idempotente
    manager.close_session("sess-1")

    assert manager.active_count() == 0
    assert session.proc.poll() is not None

    # Vérifier que le FD est bien fermé (EBADF)
    try:
        os.fstat(fd)
        fd_closed = False
    except OSError:
        fd_closed = True
    assert fd_closed is True

    # Vérifier l'absence de processus zombie dans /proc si disponible
    stat_path = f"/proc/{pid}/stat"
    if os.path.exists(stat_path):
        with open(stat_path, encoding="utf-8") as stat_file:
            stat_content = stat_file.read()
        assert ") Z " not in stat_content


def test_terminal_manager_closes_fd_on_normal_shell_exit():
    manager = TerminalManager()
    exited = []
    manager.start_session(
        "sess-exit",
        on_output=lambda *_: None,
        on_exit=lambda sid: exited.append(sid),
        shell_override="/bin/sh",
    )
    fd = manager._sessions["sess-exit"].master_fd
    proc = manager._sessions["sess-exit"].proc

    manager.write("sess-exit", "exit 0\n")

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and manager.has_session("sess-exit"):
        time.sleep(0.05)

    assert manager.has_session("sess-exit") is False
    assert proc.poll() == 0

    try:
        os.fstat(fd)
        fd_closed = False
    except OSError:
        fd_closed = True
    assert fd_closed is True
