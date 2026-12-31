"""Owned native queue and mail transports for a dedicated local workspace."""

import hashlib
import json
import os
import re
import select
import shutil
import stat
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import UUID

from logbook_cli.adapters import orca
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services import captain_handoff, orca_peer


def executable(command):
    path = shutil.which(command)
    if path is None:
        raise LbError("native notification CLI unavailable", EXIT_REFUSED)
    resolved = Path(path).resolve()
    info = resolved.stat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid not in {0, os.getuid()}
        or info.st_mode & 0o022
    ):
        raise LbError(
            "native notification CLI is not a trusted executable", EXIT_REFUSED
        )
    return {
        "path": str(resolved),
        "device": info.st_dev,
        "inode": info.st_ino,
        "mtime_ns": info.st_mtime_ns,
        "size": info.st_size,
    }


def verify_executable(record):
    if executable(record["path"]) != record:
        raise LbError("native notification CLI changed", EXIT_REFUSED)
    return record["path"]


def locate_codex_journal(session, home):
    if str(UUID(session)) != session:
        raise LbError("native Codex UUID unavailable", EXIT_REFUSED)
    root = Path(home) / "sessions"
    matches = list(root.glob(f"*/*/*/*-{session}.jsonl"))
    if len(matches) != 1 or not matches[0].resolve().is_relative_to(root.resolve()):
        raise LbError("unique Codex journal unavailable", EXIT_REFUSED)
    return matches[0]


def codex_journal(session, cwd, home):
    return read_codex_journal(locate_codex_journal(session, home), session, cwd)


def journal_identity(info):
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o022
        or info.st_size > 32 * 1024 * 1024
    ):
        raise LbError("unsafe or oversized Codex journal", EXIT_REFUSED)
    return {"device": info.st_dev, "inode": info.st_ino}


def bind_orca_journal(peer, cwd, user_text):
    path, session = orca_peer.open_codex_journal(
        peer, os.environ.get("CODEX_THREAD_ID")
    )
    if str(UUID(session)) != session:
        raise LbError("invalid original Codex journal UUID", EXIT_REFUSED)
    record = journal_record(path, session, cwd)
    active, _ = bound_journal(record)
    if (
        not active
        or not active["id"]
        or input_digest(user_text) not in active["inputs"]
    ):
        raise LbError(
            "active Codex turn does not match the exact Orca chat user boundary",
            EXIT_REFUSED,
        )
    return record, active["id"]


def journal_record(path, session, cwd):
    return {
        "path": str(path),
        "session": session,
        "cwd": cwd,
        **journal_identity(path.lstat()),
    }


@contextmanager
def watch_journal(record):
    fd = os.open(record["path"], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if journal_identity(os.fstat(fd)) != {
            "device": record["device"],
            "inode": record["inode"],
        }:
            raise LbError("original Codex journal inode changed", EXIT_REFUSED)
        with closing(select.kqueue()) as queue:
            queue.control(
                [
                    select.kevent(
                        fd,
                        filter=select.KQ_FILTER_VNODE,
                        flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                        fflags=select.KQ_NOTE_WRITE
                        | select.KQ_NOTE_DELETE
                        | select.KQ_NOTE_RENAME
                        | select.KQ_NOTE_REVOKE,
                    )
                ],
                0,
                0,
            )
            yield queue
    finally:
        os.close(fd)


def input_digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def bound_journal(record, *, after=None, message=None):
    return read_codex_journal(
        Path(record["path"]),
        record["session"],
        record["cwd"],
        expected={"device": record["device"], "inode": record["inode"]},
        after=after,
        message=message,
    )


def read_codex_journal(path, session, cwd, *, expected=None, after=None, message=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        identity = journal_identity(os.fstat(stream.fileno()))
        if expected is not None and identity != expected:
            raise LbError("original Codex journal inode changed", EXIT_REFUSED)
        raw = stream.read(32 * 1024 * 1024 + 1)
    if not raw.endswith(b"\n") or len(raw) > 32 * 1024 * 1024:
        raise LbError("incomplete Codex journal", EXIT_REFUSED)
    meta = False
    turn = None
    last = None
    following = False
    matches = []
    digest = input_digest(message) if message is not None else None
    for line in raw.splitlines():
        item = json.loads(line)
        payload = item.get("payload")
        if not isinstance(payload, dict):
            continue
        if item.get("type") == "session_meta":
            if payload.get("id") != session or payload.get("cwd") != cwd:
                raise LbError("Codex journal identity changed", EXIT_REFUSED)
            meta = True
            continue
        if not meta:
            continue
        kind = payload.get("type")
        if item.get("type") == "event_msg" and kind in {"task_started", "turn_started"}:
            turn = {"id": payload.get("turn_id"), "inputs": set()}
            attribution = payload.get("turn_attribution")
            if (
                isinstance(attribution, dict)
                and attribution.get("turn_id") == turn["id"]
            ):
                turn["trigger"] = attribution.get("turn_trigger")
                if isinstance(client_id := attribution.get("client_turn_id"), str):
                    turn["client_id_sha256"] = input_digest(client_id)
        elif item.get("type") == "event_msg" and kind in {
            "task_complete",
            "turn_aborted",
        }:
            if turn and turn["id"] == payload.get("turn_id"):
                last = {
                    **turn,
                    "completed": kind == "task_complete" and not payload.get("error"),
                    "final": payload.get("last_agent_message")
                    or turn.get("assistant_final"),
                }
                if following and digest in turn["inputs"]:
                    matches.append(last)
                if after is not None and after == turn["id"]:
                    following = last["completed"]
                turn = None
        elif (
            turn
            and item.get("type") == "response_item"
            and kind == "message"
            and payload.get("role") in {"user", "assistant"}
        ):
            user = payload["role"] == "user"
            content = payload.get("content", [])
            text = "".join(
                part["text"]
                for part in content
                if isinstance(part, dict)
                and part.get("type") == ("input_text" if user else "output_text")
                and isinstance(part.get("text"), str)
            )
            if user:
                input_hash = input_digest(text)
                if "first_input" not in turn:
                    turn["first_input"] = input_hash
                    turn["first_input_text_only"] = bool(content) and all(
                        isinstance(part, dict)
                        and part.get("type") == "input_text"
                        and isinstance(part.get("text"), str)
                        for part in content
                    )
                turn["inputs"].add(input_hash)
            elif payload.get("phase") == "final_answer":
                turn["assistant_final"] = text
    if not meta:
        raise LbError("Codex journal metadata unavailable", EXIT_REFUSED)
    if after is not None:
        if not following:
            raise LbError(
                "original Codex journal turn baseline unavailable", EXIT_REFUSED
            )
        if turn and digest in turn["inputs"]:
            matches.append(turn)
        return matches
    return turn, last


def anchor(agent):
    return orca_peer.process_anchor(orca_peer.auto_anchor(agent))


def queue(path, recipient, message):
    result = subprocess.run(
        [
            path,
            "queue",
            "--thread",
            recipient["identity"]["session_id"],
            "--resume",
            "--message",
            message,
        ],
        cwd=recipient["cwd"],
        env=os.environ | {"CODEX_HOME": recipient["home"]},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=8,
        check=False,
    )
    # Exit 0 only proves command completion. An active-writer warning can
    # accompany a committed queue entry and is never a retry instruction.
    return {
        "state": "unknown",
        "exit": result.returncode,
        "warning": bool(result.stderr),
    }


def wait_sender_origin(path):
    """Wait only for an actual directory change during the owned sender handoff."""
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with closing(select.kqueue()) as queue:
            change = select.kevent(
                fd,
                filter=select.KQ_FILTER_VNODE,
                flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                fflags=select.KQ_NOTE_WRITE,
            )
            queue.control([change], 0, 0)
            deadline = time.monotonic() + 5
            while True:
                try:
                    return json.loads(captain_handoff.trusted_file(path))
                except FileNotFoundError:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not queue.control(None, 1, remaining):
                        raise LbError(
                            "Orca sender creation was not recorded", EXIT_REFUSED
                        )
    finally:
        os.close(fd)


def mail(path, binding, message, notice_id, persist):
    with tempfile.TemporaryDirectory(prefix="lb-notice-") as private:
        directory = Path(private)

        def record(data):
            persist({"cleanup": "unverified"} | data)
            captain_handoff.save(directory, data, "origin")

        creation = {
            "cleanup": "creation_unverified",
            "launch_title": orca.sender_title(notice_id),
            "runtime_id": binding["runtime_locator"]["runtime_id"],
        }
        try:
            orca.notification(
                path,
                binding,
                notice_id,
                directory,
                record,
                monitoring_body=message,
                before_create=lambda: persist(creation),
            )
        except orca.SenderNotStarted:
            persist(creation | {"cleanup": "absent", "reason": "local_cli_not_started"})
            return {"state": "not_submitted"}
        origin = json.loads(captain_handoff.trusted_file(directory / "origin"))
        try:
            refused = captain_handoff.trusted_file(directory / "receipt.refused")
        except FileNotFoundError:
            refused = b""
        if (
            refused == b"preflight_refused\n"
            and captain_handoff.trusted_file(directory / "sender").decode()
            == origin["sender_handle"]
        ):
            return {"state": "not_submitted", "reason": "pre_send_gate_closed"}
        receipt = orca.notification_receipt(notice_id, directory, origin)
        return {"state": "submitted", "message_id": receipt["message_id"]}


def mail_input(path, binding, sender, known_id, entry, locator):
    """Read native mail evidence without granting a chat turn based on copied text."""
    address = binding["runtime_locator"]["recipient"]["address"]
    result = exact_request(
        path,
        binding,
        "orchestration",
        "inbox",
        "--terminal",
        address,
        "--limit",
        "100",
        "--full",
    )
    rows = orca.rows(result, "messages")
    headers = "\n".join(line for line in entry["text"].splitlines() if line != locator)
    matches = []
    for row in rows:
        identifier = row.get("messageId", row.get("message_id", row.get("id")))
        if (
            isinstance(identifier, str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:_.-]{0,127}", identifier)
            and row.get("from_handle") == sender
            and row.get("to_handle") == address
            and row.get("body") == locator
            and (known_id is None or identifier == known_id)
            and re.search(
                r"(?<![\w:.-])" + re.escape(identifier) + r"(?![\w:.-])", headers
            )
        ):
            matches.append(identifier)
    if len(matches) != 1:
        raise LbError(
            "original Orca mail ID is not correlated to chat input", EXIT_REFUSED
        )
    # The installed public read projects role/kind/text without the mail
    # source or turn identifier. An exact mailbox row and matching text
    # can be presented for reconciliation but cannot authorize wake-action.
    raise LbError(
        "Orca transcript does not prove the original mail-to-turn relationship",
        EXIT_REFUSED,
    )


def exact_request(path, binding, *args):
    runtime, result = orca.request(path, *args)
    if runtime != binding["runtime_locator"]["runtime_id"]:
        raise LbError("Orca notification runtime changed", EXIT_REFUSED)
    return result


def direct(path, binding, message):
    result = exact_request(
        path, binding, "agent", "send", binding["session_id"], message
    )
    receipt = result.get("receipt")
    if (
        result.get("status") != "accepted"
        or not isinstance(receipt, dict)
        or orca.identity(receipt.get("orcaSessionId")) != binding["session_id"]
    ):
        raise LbError(
            "Orca direct acceptance is unavailable for the exact chat", EXIT_REFUSED
        )
    request_id = receipt.get("requestId")
    if not isinstance(request_id, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9:_-]{0,127}", request_id
    ):
        raise LbError("Orca direct request ID unavailable", EXIT_REFUSED)
    return {"state": "submitted", "request_id": request_id}


def wait_direct(path, binding, request_id):
    evidence = exact_request(
        path, binding, "agent", "wait", request_id, "--timeout", "5"
    )
    if (
        evidence.get("requestId") != request_id
        or orca.identity(evidence.get("orcaSessionId")) != binding["session_id"]
    ):
        raise LbError(
            "Orca wait receipt is not from the exact request and chat", EXIT_REFUSED
        )
    return evidence
