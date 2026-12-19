"""Observe the protected Codex app-server through its host-owned stdio."""

import base64
import hashlib
import json
import os
import select
import socket
import struct
import time
from threading import Event
from uuid import UUID

from logbook_cli.adapters import herdr
from logbook_cli.document import EXIT_REFUSED, LbError

LIMIT = 16 * 1024 * 1024
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
THREAD_CHANGES = {"thread/start", "thread/resume", "thread/fork"}


def refuse(message):
    raise LbError(message, EXIT_REFUSED)


def receive_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            raise EOFError
        data.extend(chunk)
    return bytes(data)


def upgrade(stream, connection):
    if not stream.readline(4096).startswith(b"GET "):
        refuse("Expected Codex WebSocket upgrade")
    headers = {}
    for _ in range(40):
        line = stream.readline(4096)
        if line == b"\r\n":
            break
        name, sep, value = line.partition(b":")
        if not sep or not line.endswith(b"\r\n"):
            refuse("Invalid Codex WebSocket headers")
        headers[name.lower()] = value.strip()
    else:
        refuse("Codex WebSocket headers exceed limit")
    key = headers.get(b"sec-websocket-key", b"")
    if (
        headers.get(b"upgrade", b"").lower() != b"websocket"
        or len(base64.b64decode(key, validate=True)) != 16
    ):
        refuse("Invalid Codex WebSocket key")
    accept = base64.b64encode(
        hashlib.sha1(key + GUID.encode(), usedforsecurity=False).digest()
    )
    connection.sendall(
        b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
        b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n"
    )


def send_frame(connection, data, opcode=1):
    size = len(data)
    if size < 126:
        length = bytes((size,))
    elif size <= 65535:
        length = bytes((126,)) + struct.pack("!H", size)
    else:
        length = bytes((127,)) + struct.pack("!Q", size)
    connection.sendall(bytes((0x80 | opcode,)) + length + data)


def receive_message(stream, connection):
    message = bytearray()
    active = False
    while True:
        flags, size = receive_exact(stream, 2)
        opcode = flags & 15
        final = bool(flags & 0x80)
        if flags & 0x70 or not size & 0x80:
            refuse("Invalid Codex WebSocket frame")
        size &= 0x7F
        if size == 126:
            size = struct.unpack("!H", receive_exact(stream, 2))[0]
        elif size == 127:
            size = struct.unpack("!Q", receive_exact(stream, 8))[0]
        if size + len(message) > LIMIT or opcode >= 8 and (size > 125 or not final):
            refuse("Codex WebSocket message exceeds limit")
        mask = receive_exact(stream, 4)
        payload = bytes(
            value ^ mask[i % 4] for i, value in enumerate(receive_exact(stream, size))
        )
        if opcode == 8:
            raise EOFError
        if opcode == 9:
            send_frame(connection, payload, 10)
            continue
        if opcode == 10:
            continue
        if opcode != (0 if active else 1):
            refuse("Expected a Codex JSON text message")
        message.extend(payload)
        if final:
            return bytes(message)
        active = True


class Session:
    """Pin one actual thread created by the trusted backend on this transport."""

    def __init__(self, cwd, report):
        self.cwd = str(cwd)
        self.report = report
        self.pending = {}
        self.opened = set()
        self.registration_attempt = None
        self.session_id = None
        self.failed = Event()

    def request(self, value):
        method = value.get("method")
        if method is not None and value.get("id") in self.pending:
            refuse("Codex reused an in-flight thread request ID")
        if method in THREAD_CHANGES:
            identifier = value.get("id")
            if method == "thread/fork":
                refuse("A protected Codex pane cannot fork its native thread")
            params = value.get("params") or {}
            if (
                type(identifier) not in (int, str)
                or not isinstance(params, dict)
                or identifier in self.pending
                or len(self.pending) + len(self.opened) >= 8
            ):
                refuse("Invalid protected Codex thread/start request")
            if params.get("cwd") not in (None, self.cwd):
                refuse("Codex requested a different working directory")
            expected = params.get("threadId") if method == "thread/resume" else None
            if self.session_id is not None and expected != self.session_id:
                refuse(
                    "A protected Codex pane cannot create or resume a different native thread"
                )
            if method == "thread/resume" and expected not in self.opened:
                refuse(
                    "Codex tried to resume a thread outside the owned app-server launch"
                )
            self.pending[identifier] = expected
            # The app-server is already inside the verified outer Seatbelt.
            # Codex's nested macOS sandbox cannot install another profile.
            return value | {
                "params": params | {"cwd": self.cwd, "sandbox": "danger-full-access"}
            }
        if method == "turn/start":
            params = value.get("params") or {}
            if not isinstance(params, dict) or params.get("cwd") not in (
                None,
                self.cwd,
            ):
                refuse("Codex requested a different turn working directory")
            thread = params.get("threadId")
            if thread not in self.opened or self.session_id not in (None, thread):
                refuse("Codex turn does not target the verified native thread")
            if self.session_id is None:
                self.registration_attempt = thread
                self.report(thread)
                self.session_id = thread
            return value | {
                "params": params
                | {"cwd": self.cwd, "sandboxPolicy": {"type": "dangerFullAccess"}}
            }
        if (
            self.session_id
            and method in {"thread/unsubscribe", "thread/archive"}
            and (value.get("params") or {}).get("threadId") == self.session_id
        ):
            refuse("Exit the protected pane to close the native thread")
        return value

    def response(self, value):
        method = value.get("method")
        params = value.get("params", {})
        if isinstance(params, dict) and (
            method in {"thread/closed", "thread/archived"}
            or method == "thread/status/changed"
            and params.get("status", {}).get("type") in {"notLoaded", "systemError"}
        ):
            retired = params.get("threadId")
            self.opened.discard(retired)
            if self.session_id is not None and retired == self.session_id:
                refuse("Protected Codex native thread is no longer live")
        request = value.get("id")
        if request not in self.pending or not ("result" in value or "error" in value):
            return
        expected = self.pending.pop(request)
        if "error" in value:
            return
        thread = (
            value["result"].get("thread") if isinstance(value["result"], dict) else None
        )
        if not isinstance(thread, dict) or thread.get("cwd") != self.cwd:
            refuse("Codex thread response does not match the protected launch")
        identifier = thread.get("id")
        try:
            valid = str(UUID(identifier)) == identifier
        except (ValueError, TypeError, AttributeError):
            valid = False
        if not valid or expected is not None and identifier != expected:
            refuse("Codex app-server did not furnish a native thread ID")
        self.opened.add(identifier)


class PaneReporter:
    """Publish exactly one fixed-scope Herdr native session event on the host."""

    def __init__(self, server, pane, socket_path, terminal):
        self.server, self.pane, self.socket_path, self.terminal = (
            server,
            pane,
            socket_path,
            terminal,
        )

    def pane_observation(self):
        pane = (
            herdr.invoke("local", "pane", "get", self.pane, server=self.server)
            .get("result", {})
            .get("pane", {})
        )
        if pane.get("pane_id") != self.pane or pane.get("terminal_id") != self.terminal:
            refuse("Herdr terminal changed during protected launch")
        return pane

    def session(self):
        session = self.pane_observation().get("agent_session")
        if session is None:
            return None
        if (
            not isinstance(session, dict)
            or session.get("kind") != "id"
            or session.get("agent") != "codex"
            or session.get("source") != "herdr:codex"
            or not isinstance(session.get("value"), str)
        ):
            refuse("Herdr returned a different native session reference")
        return session["value"]

    def report(self, session):
        observed = self.session()
        if observed and session is not None and observed != session:
            refuse("Herdr already reports a different native session")
        seq = time.time_ns()
        request = {
            "id": f"lbkit-native-{seq}",
            "method": "pane.report_agent_session",
            "params": {
                "pane_id": self.pane,
                "agent": "codex",
                "source": "herdr:codex",
                "agent_session_id": session,
                "seq": seq,
            },
        }
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(3)
            connection.connect(self.socket_path)
            connection.sendall(json.dumps(request).encode() + b"\n")
            with connection.makefile("rb") as stream:
                reply = json.loads(stream.readline(65536))
        if reply.get("id") != request["id"] or not isinstance(
            reply.get("result"), dict
        ):
            refuse("Herdr refused the protected native session event")
        if session is not None:
            if self.session() != session:
                refuse("Herdr did not read back the protected native session")

    def clear(self, session):
        if self.session() == session:
            self.report(None)


def relay(listener, frontend, backend, identity, peer_check):
    """Connect the owned TUI to the owned app-server. No Agent RPC reaches Herdr."""
    listener.settimeout(15)
    try:
        client, _ = listener.accept()
        with client:
            if not peer_check(client, frontend.pid):
                refuse("Codex frontend was not started by the protected host")
            client.settimeout(5)
            with client.makefile("rb", buffering=0) as incoming:
                upgrade(incoming, client)
                pending = bytearray()
                while frontend.poll() is None and backend.poll() is None:
                    readable, _, _ = select.select(
                        [client, backend.stdout], [], [], 0.25
                    )
                    if client in readable:
                        raw = receive_message(incoming, client)
                        value = json.loads(raw)
                        try:
                            value = identity.request(value)
                        except LbError as exc:
                            if "id" not in value:
                                raise
                            error = {
                                "id": value["id"],
                                "error": {
                                    "code": -32602,
                                    "message": exc.message,
                                },
                            }
                            send_frame(client, json.dumps(error).encode())
                        else:
                            backend.stdin.write(json.dumps(value).encode() + b"\n")
                            backend.stdin.flush()
                    if backend.stdout in readable:
                        chunk = os.read(backend.stdout.fileno(), 65536)
                        if not chunk:
                            break
                        pending.extend(chunk)
                        while (end := pending.find(b"\n")) >= 0:
                            raw = bytes(pending[:end])
                            del pending[: end + 1]
                            if len(raw) > LIMIT:
                                refuse("Codex app-server response exceeds limit")
                            # A trusted registered login wrapper can print a prelude.
                            if not raw.startswith(b"{"):
                                if identity.pending or identity.opened:
                                    refuse("Invalid Codex app-server output")
                                continue
                            value = json.loads(raw)
                            identity.response(value)
                            send_frame(client, raw)
                        if len(pending) > LIMIT:
                            refuse("Codex app-server response exceeds limit")
    except (OSError, ValueError, EOFError, LbError, AttributeError) as exc:
        identity.failed.set()
        if frontend.poll() is None and not isinstance(exc, EOFError):
            # Avoid printing server payloads, paths, or credential-bearing config.
            import sys

            message = exc.message if isinstance(exc, LbError) else type(exc).__name__
            print(f"Protected Codex transport refused: {message}", file=sys.stderr)
    finally:
        identity.failed.set()
