"""Owner-scoped Codex App Server queue and turn evidence over a pinned Unix socket."""

import base64
import hashlib
import json
import os
import socket
import stat
import struct
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services import orca_peer

FRAME_LIMIT = 1024 * 1024
WEBSOCKET_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def refuse():
    return LbError("Exact Codex App Server queue evidence is unavailable", EXIT_REFUSED)


class QueueNotAttempted(LbError):
    """The socket or idle gate failed before the queue RPC."""


class QueueUnavailable(QueueNotAttempted):
    def __init__(self):
        super().__init__("codex_queue_api_unavailable", EXIT_REFUSED)


class RPCError(LbError):
    def __init__(self, response):
        super().__init__("Codex App Server rejected its RPC", EXIT_REFUSED)
        code = response.get("code")
        self.rpc_code = code if type(code) is int else None
        self.native_message = response.get("message", "")


def socket_record(path, home):
    path = Path(path)
    home = Path(home)
    try:
        if (
            not path.is_absolute()
            or path != path.resolve()
            or not path.is_relative_to(home)
        ):
            raise refuse()
        info = path.lstat()
        parent = path.parent.stat()
        root = home.stat()
    except (OSError, RuntimeError) as exc:
        raise refuse() from exc
    if (
        not stat.S_ISSOCK(info.st_mode)
        or info.st_uid != os.getuid()
        or parent.st_uid != os.getuid()
        or parent.st_mode & 0o077
        or root.st_uid != os.getuid()
        or root.st_mode & 0o077
    ):
        raise refuse()
    return {"path": str(path), "device": info.st_dev, "inode": info.st_ino}


def socket_peer(connection, binary):
    if sys.platform != "darwin":
        raise refuse()
    # Darwin SOL_LOCAL / LOCAL_PEERPID identify the other end of the socket.
    pid = struct.unpack("i", connection.getsockopt(0, 2, 4))[0]
    info = orca_peer.read_process(pid)
    if info.uid != os.geteuid() or orca_peer.process_executable(pid) != binary:
        raise refuse()
    return {"pid": pid, "birth": [info.seconds, info.microseconds]}


class Connection:
    def __init__(self, sock):
        self.sock = sock
        self.deadline = time.monotonic() + 4
        self.stream = sock.makefile("rb")
        self.sequence = 0

    def timeout(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        self.sock.settimeout(remaining)

    def handshake(self):
        key = base64.b64encode(os.urandom(16))
        self.timeout()
        self.sock.sendall(
            b"GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + key + b"\r\n\r\n"
        )
        if not self.stream.readline(512).startswith(b"HTTP/1.1 101 "):
            raise refuse()
        headers = {}
        for _ in range(24):
            self.timeout()
            line = self.stream.readline(1024)
            if line == b"\r\n":
                break
            if not line.endswith(b"\r\n") or b":" not in line:
                raise refuse()
            name, value = line.rstrip(b"\r\n").split(b":", 1)
            headers[name.lower()] = value.strip()
        else:
            raise refuse()
        expected = base64.b64encode(hashlib.sha1(key + WEBSOCKET_GUID).digest())
        if headers.get(b"sec-websocket-accept") != expected:
            raise refuse()

    def write(self, payload, opcode=1):
        mask = os.urandom(4)
        size = len(payload)
        if size > 65535:
            raise refuse()
        header = (
            bytes([128 | opcode, 128 | size])
            if size < 126
            else bytes([128 | opcode, 254]) + struct.pack("!H", size)
        )
        self.timeout()
        self.sock.sendall(
            header
            + mask
            + bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        )

    def read(self, size):
        self.timeout()
        value = self.stream.read(size)
        if len(value) != size:
            raise refuse()
        return value

    def rpc(self, method, params):
        self.sequence += 1
        self.notify(method, params, self.sequence)
        for _ in range(128):
            opcode, size = self.read(2)
            if size & 128 or opcode not in {0x81, 0x89, 0x8A}:
                raise refuse()
            if size >= 126:
                size = int.from_bytes(self.read(2 if size == 126 else 8), "big")
            if size > FRAME_LIMIT or (opcode != 0x81 and size > 125):
                raise refuse()
            data = self.read(size)
            if opcode == 0x89:
                self.write(data, opcode=10)
            if opcode != 0x81:
                continue
            response = json.loads(data)
            if isinstance(response, dict) and response.get("id") == self.sequence:
                if isinstance(response.get("result"), dict):
                    return response["result"]
                if isinstance(response.get("error"), dict):
                    raise RPCError(response["error"])
                raise refuse()
        raise refuse()

    def notify(self, method, params, identifier=None):
        body = {"jsonrpc": "2.0", "method": method, "params": params}
        if identifier is not None:
            body["id"] = identifier
        self.write(json.dumps(body).encode())


@contextmanager
def app_server(recipient, binary):
    stored = recipient["app_server"]
    home = recipient["home"]
    path = stored["path"]
    try:
        if socket_record(path, home) != {
            k: stored[k] for k in ("path", "device", "inode")
        }:
            raise refuse()
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(4)
            sock.connect(path)
            peer = socket_peer(sock, binary)
            if stored.get("peer", peer) != peer:
                raise refuse()
            connection = Connection(sock)
            with connection.stream:
                connection.handshake()
                response = connection.rpc(
                    "initialize",
                    {
                        "clientInfo": {"name": "lbkit", "version": "1"},
                        "capabilities": {"experimentalApi": True},
                    },
                )
                if response.get("codexHome") != home:
                    raise refuse()
                connection.write(b'{"jsonrpc":"2.0","method":"initialized"}')
                yield connection, peer
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise refuse() from exc


def thread(connection, recipient, status):
    session = recipient["identity"]["session_id"]
    result = connection.rpc("thread/read", {"threadId": session, "includeTurns": False})
    record = result.get("thread")
    if (
        not isinstance(record, dict)
        or record.get("id") != session
        or record.get("cwd") != recipient["cwd"]
        or record.get("path") != recipient["journal_path"]
        or record.get("status", {}).get("type") != status
    ):
        raise refuse()
    return session


def user_input(message):
    return [{"type": "text", "text": message, "text_elements": []}]


def matches_input(value, message):
    return (
        isinstance(value, list)
        and len(value) == 1
        and isinstance(value[0], dict)
        and value[0].get("type") == "text"
        and value[0].get("text") == message
        and value[0].get("text_elements", []) == []
    )


def check_queue(connection, recipient):
    """Negotiate support without submitting input to any real thread."""
    session = recipient["identity"]["session_id"]
    try:
        queue = connection.rpc("thread/queue/list", {"threadId": session, "limit": 1})
        if queue.get("data") != [] or queue.get("nextCursor") is not None:
            raise LbError("Dedicated Codex queue must be empty", EXIT_REFUSED)
        try:
            # In the pinned protocol the add handler parses ThreadId before
            # thread lookup or enqueue. A non-UUID can never select a thread.
            connection.rpc(
                "thread/queue/add",
                {
                    "threadId": "lbkit-invalid-thread-id",
                    "input": [],
                    "clientUserMessageId": "lbkit-capability-check",
                },
            )
        except RPCError as error:
            if error.rpc_code == -32600 and str(error.native_message).startswith(
                "invalid thread id:"
            ):
                return
            raise QueueUnavailable() from error
    except RPCError as error:
        raise QueueUnavailable() from error
    raise QueueUnavailable()


def enqueue(binary, recipient, message):
    attempted = False
    client_id = uuid4().hex
    try:
        with app_server(recipient, binary) as (connection, _):
            session = thread(connection, recipient, "idle")
            attempted = True
            result = connection.rpc(
                "thread/queue/add",
                {
                    "threadId": session,
                    "clientUserMessageId": client_id,
                    "input": user_input(message),
                },
            ).get("queuedSubmission")
            if (
                not isinstance(result, dict)
                or not isinstance(result.get("id"), str)
                or not result["id"]
                or result.get("clientUserMessageId") != client_id
                or not matches_input(result.get("input"), message)
            ):
                raise refuse()
            return {
                "state": "submitted",
                "queue_id": result["id"],
                "client_id_sha256": hashlib.sha256(client_id.encode()).hexdigest(),
            }
    except RPCError as error:
        if not attempted:
            raise QueueNotAttempted(error.message, EXIT_REFUSED) from error
        if error.rpc_code == -32601 or (
            error.rpc_code == -32600
            and error.native_message == "user message queue is unavailable"
        ):
            raise QueueUnavailable() from error
        raise
    except LbError as error:
        if not attempted:
            raise QueueNotAttempted(error.message, EXIT_REFUSED) from error
        raise


def first_item(connection, recipient, turn):
    session = thread(connection, recipient, "active")
    result = connection.rpc(
        "thread/items/list",
        {
            "threadId": session,
            "turnId": turn,
            "limit": 1,
            "deferImages": True,
            "sortDirection": "asc",
        },
    )
    rows = result.get("data")
    if (
        not isinstance(rows, list)
        or len(rows) != 1
        or rows[0].get("turnId") != turn
        or rows[0].get("item", {}).get("type") != "userMessage"
    ):
        raise refuse()
    return rows[0]["item"]


def verify_registration(connection, recipient, active_turn):
    item = first_item(connection, recipient, active_turn["id"])
    text = "".join(
        entry["text"]
        for entry in item["content"]
        if isinstance(entry, dict)
        and entry.get("type") == "text"
        and isinstance(entry.get("text"), str)
    )
    if not text or hashlib.sha256(text.encode()).hexdigest() != active_turn.get(
        "first_input"
    ):
        raise refuse()


def verify_input(binary, recipient, turn, client_id_sha256, message):
    with app_server(recipient, binary) as (connection, _):
        item = first_item(connection, recipient, turn)
        client_id = item.get("clientId")
        if (
            not isinstance(client_id, str)
            or hashlib.sha256(client_id.encode()).hexdigest() != client_id_sha256
            or not matches_input(item.get("content"), message)
        ):
            raise refuse()
