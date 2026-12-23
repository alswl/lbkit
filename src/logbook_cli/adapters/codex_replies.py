"""Read a local, owned Codex session's response to an exact preparation prompt."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from logbook_cli import state
from logbook_cli.document import EXIT_REFUSED, LbError


@dataclass(frozen=True)
class Reply:
    status: str
    observed_at: str
    digest: str
    evidence: str


@dataclass(frozen=True)
class ActiveTurn:
    turn_id: str


@dataclass(frozen=True)
class InvalidEvidenceType:
    observed_at: datetime


def _text(payload, kind):
    parts = payload.get("content", ())
    if not isinstance(parts, list) or any(not isinstance(part, dict) for part in parts):
        return ""
    return "".join(
        part["text"]
        for part in parts
        if part.get("type") == kind and isinstance(part.get("text"), str)
    )


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _time(item):
    value = item.get("timestamp")
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return moment if moment.utcoffset() is not None else None


def read_reply(
    session_id: str,
    directory: Path,
    request_id: str,
    prompt_digest: str | None,
    not_before: datetime,
    *,
    journal_root: Path | None = None,
    decode_reply: Callable[[str, str, datetime], Reply | InvalidEvidenceType | None] | None = None,
    require_completed_turn: bool = False,
    active_only: bool = False,
    expected_turn: str | None = None,
    continue_after_no_match: bool = False,
) -> Reply | InvalidEvidenceType | ActiveTurn | None:
    decode_reply = decode_reply or _result
    try:
        if str(uuid.UUID(session_id)) != session_id:
            raise ValueError("noncanonical ID")
    except ValueError as exc:
        raise LbError(
            "native Codex session identity unavailable", EXIT_REFUSED
        ) from exc
    root = (
        journal_root
        if journal_root is not None
        else Path.home() / ".codex" / "sessions"
    )
    matches = list(root.glob(f"*/*/*/*-{session_id}.jsonl"))
    if len(matches) != 1 or not matches[0].resolve().is_relative_to(root.resolve()):
        raise LbError(
            "a unique native Codex session journal is unavailable", EXIT_REFUSED
        )

    fd = os.open(matches[0], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        meta = os.fstat(handle.fileno())
        if (
            not stat.S_ISREG(meta.st_mode)
            or meta.st_uid != os.getuid()
            or meta.st_mode & 0o022
        ):
            raise LbError("unsafe native Codex journal", EXIT_REFUSED)
        verified = False
        awaiting = False
        turn: tuple[str, datetime] | None = None
        cwd_conflict = False
        prompt_at: datetime | None = None
        last_message: tuple[str, datetime] | None = None
        for raw in handle:
            if not raw.endswith(b"\n"):
                break  # A writer may still be appending its last record.
            item = json.loads(raw)
            if not isinstance(item, dict) or not isinstance(item.get("payload"), dict):
                continue
            payload = item["payload"]
            if item.get("type") == "session_meta":
                cwd = payload.get("cwd")
                if (
                    payload.get("id") != session_id
                    or not isinstance(cwd, str)
                    or Path(cwd).resolve() != directory.resolve()
                ):
                    raise LbError(
                        "native Codex session or work directory changed", EXIT_REFUSED
                    )
                verified = True
                awaiting = False
                turn = prompt_at = last_message = None
                cwd_conflict = False
                continue
            if not verified:
                continue
            if item.get("type") == "turn_context":
                if turn is not None and payload.get("turn_id") == turn[0]:
                    cwd = payload.get("cwd")
                    if (
                        not isinstance(cwd, str)
                        or not Path(cwd).is_absolute()
                        or Path(cwd).resolve() != directory.resolve()
                    ):
                        cwd_conflict = True
                        awaiting = False
                        prompt_at = last_message = None
                continue
            kind = payload.get("type")
            if item.get("type") == "event_msg":
                if kind not in ("task_started", "task_complete", "turn_aborted"):
                    continue
                turn_id = payload.get("turn_id")
                when = _time(item)
                if (
                    kind == "task_complete"
                    and turn is not None
                    and turn_id == turn[0]
                    and not active_only and last_message is not None
                    and when is not None
                    and when >= last_message[1]
                    and payload.get("error") is None
                    and payload.get("last_agent_message") == last_message[0]
                ):
                    decoded = decode_reply(last_message[0], request_id, when)
                    if decoded is not None or not continue_after_no_match:
                        return decoded
                awaiting = False
                turn = prompt_at = last_message = None
                cwd_conflict = False
                if (
                    kind == "task_started"
                    and isinstance(turn_id, str)
                    and turn_id.strip()
                    and (expected_turn is None or turn_id == expected_turn)
                    and when is not None
                ):
                    turn = (turn_id, when)
                continue
            if item.get("type") != "response_item" or kind != "message":
                continue
            role = payload.get("role")
            if role in ("user", "assistant"):
                last_message = None
            if role == "user":
                awaiting = False
                prompt_at = None
            when = _time(item)
            if when is None or when < not_before:
                continue
            if role == "user":
                awaiting = (
                    not cwd_conflict
                    and (
                        prompt_digest is None or _digest(_text(payload, "input_text")) == prompt_digest
                    )
                )
                if awaiting and turn is not None and when >= turn[1] >= not_before:
                    prompt_at = when
            elif role == "assistant" and awaiting and not active_only:
                phase, status = payload.get("phase"), payload.get("status")
                if phase == "final_answer" and status == "completed" and not require_completed_turn:
                    return decode_reply(_text(payload, "output_text"), request_id, when)
                # Unmarked messages need the turn's matching terminal record.
                if (
                    ((phase is None and status is None) or (phase == "final_answer" and status == "completed"))
                    and prompt_at is not None
                    and when >= prompt_at
                ):
                    last_message = (_text(payload, "output_text"), when)
    if not verified:
        raise LbError("native Codex session metadata unavailable", EXIT_REFUSED)
    if active_only and awaiting and prompt_at is not None and turn is not None:
        return ActiveTurn(turn[0])
    return None


def _result(
    message: str, request_id: str, when: datetime
) -> Reply | InvalidEvidenceType | None:
    try:
        value = json.loads(message, object_pairs_hook=state.unique_object)
    except (TypeError, ValueError, RecursionError):
        return None
    if (
        not isinstance(value, dict)
        or set(value) != {"self_check", "status", "evidence"}
        or value["self_check"] != request_id
        or value["status"] not in ("passed", "failed")
    ):
        return None
    evidence = value["evidence"]
    if not isinstance(evidence, str):
        return InvalidEvidenceType(when)
    if not evidence.strip():
        return None
    return Reply(value["status"], when.isoformat(), _digest(message), evidence.strip())


def read_task_result(
    session_id, directory, operation_id, prompt_digest, not_before, result_digest, *,
    journal_root=None, expected_turn=None,
):
    """Match the exact authorized prompt and completed native assistant result."""
    def decode(message, request_id, when):
        try:
            payload = json.loads(message, object_pairs_hook=state.unique_object)
        except (TypeError, ValueError, RecursionError):
            return None
        if payload != {"operation_id": request_id, "result_sha256": result_digest}:
            return None
        return Reply("passed", when.isoformat(), _digest(message), result_digest)

    return read_reply(
        session_id, directory, operation_id, prompt_digest, not_before,
        decode_reply=decode, require_completed_turn=True, journal_root=journal_root,
        expected_turn=expected_turn,
    )
