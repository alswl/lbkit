"""Native evidence for the local guidance conversation."""

import hashlib
import json
import os
import re
import secrets
from itertools import takewhile
from pathlib import Path

from logbook_cli.adapters import herdr
from logbook_cli.document import EXIT_REFUSED, LbError

LOCATION = ("workspace_id", "tab_id", "pane_id")
TARGET = (*LOCATION, "terminal_id")


def refuse(message):
    raise LbError(message, EXIT_REFUSED)


def object_at(value, *keys):
    path = []
    for key in keys:
        path.append(key)
        if key not in value:
            refuse(f"missing {'.'.join(path)}")
        value = value[key]
        if not isinstance(value, dict):
            refuse(f"invalid {'.'.join(path)}")
    return value


def field(record, key, path, expected=None):
    name = f"{path}.{key}"
    if key not in record:
        refuse(f"missing {name}")
    value = record[key]
    if not isinstance(value, str) or not value.strip():
        refuse(f"invalid {name}")
    if expected is not None and expected != value:
        refuse(f"mismatched {name}")
    return value


def creation(receipt, workspace):
    tab_path = "result.tab"
    pane_path = "result.root_pane"
    tab = object_at(receipt, "result", "tab")
    tab_id = field(tab, "tab_id", tab_path)
    if "workspace_id" in tab:
        field(tab, "workspace_id", tab_path, workspace)
    pane = object_at(receipt, "result", "root_pane")
    expected = {"workspace_id": workspace, "tab_id": tab_id}
    target = {key: field(pane, key, pane_path, expected.get(key)) for key in TARGET}
    herdr.validate_binding(
        {
            **{key: target[key] for key in LOCATION},
            "observed_at": "2000-01-01T00:00:00Z",
        }
    )
    return target


def match_pane(record, path, target, cwd):
    for key, value in target.items():
        field(record, key, path, value)
    field(record, "cwd", path, cwd)
    if record.get("foreground_cwd") is not None:
        field(record, "foreground_cwd", path, cwd)


def live_identity(pane, agent, target, cwd, runtime):
    ids = {}
    absent = []
    for path, record in (("result.pane", pane), ("result.agent", agent)):
        match_pane(record, path, target, cwd)
        field(record, "agent", path, runtime)
        status = field(record, "agent_status", path)
        if status not in ("idle", "done"):
            refuse(f"{path}.agent_status is {status!r}. Inspect the existing input.")
        if record.get("launch_pending") is True:
            refuse(f"{path}.launch_pending is true. Inspect the existing input.")
        if record.get("interactive_ready") is False:
            refuse(f"{path}.interactive_ready is false. Inspect the existing input.")
        ref_path = f"{path}.agent_session"
        ref = record.get("agent_session")
        if ref is None:
            absent.append(
                f"{ref_path} {'null' if 'agent_session' in record else 'omitted'}"
            )
        else:
            if not isinstance(ref, dict) or ref.get("kind") != "id":
                refuse(f"invalid {ref_path}: expected a native ID reference")
            field(ref, "source", ref_path)
            field(ref, "agent", ref_path, runtime)
            ids[ref_path] = field(ref, "value", ref_path)
        for key in ("session_id", "agent_session_id"):
            if record.get(key) is not None:
                ids[f"{path}.{key}"] = field(record, key, path)
    if len(set(ids.values())) > 1:
        refuse(f"conflicting native IDs at {', '.join(ids)}")
    return next(iter(ids.values()), None), None if ids else "; ".join(absent)


def assistant_reply(before, after, marker, neutral=False):
    """Require a fresh standalone marker in a rendered assistant block."""
    if marker in before:
        refuse("confirmation marker already present. Inspect the original turn.")
    previous = before.splitlines()
    lines = after.splitlines()
    shared = sum(
        1 for _ in takewhile(lambda pair: pair[0] == pair[1], zip(previous, lines))
    )
    reply = []
    for line in lines[shared:]:
        rendered = line.strip()
        if rendered.startswith(("›", "❯", ">")):
            reply = []
        elif rendered.startswith(("• ", "● ", "⏺ ")):
            reply.append(rendered[2:])
        elif reply:
            reply.append(rendered)
        if reply and reply[-1] == marker:
            if not neutral:
                return "\n".join(reply)
            if rendered == f"• {marker}":
                return marker
    refuse(
        "fresh assistant confirmation missing. Read the original turn before retrying."
    )


class Seat:
    def __init__(self, session):
        self.session = session or os.environ.get("HERDR_SESSION")
        status = self.call("status", "--json")
        server = object_at(status, "server")
        socket = field(server, "socket", "server")
        inherited = os.environ.get("HERDR_SOCKET_PATH")
        if (
            server.get("running") is not True
            or server.get("compatible") is not True
            or (self.session and server.get("session") != self.session)
            or not inherited
            or Path(socket).resolve() != Path(inherited).resolve()
        ):
            refuse(
                "Herdr server differs from the calling pane's socket. Use its named session."
            )
        self.socket = str(Path(socket).resolve())
        caller = os.environ.get("HERDR_PANE_ID")
        if not caller:
            refuse("calling Herdr pane unavailable")
        pane = self.get("pane", caller)
        for key in LOCATION:
            expected = os.environ.get("HERDR_" + key.upper())
            if not expected:
                refuse(f"calling Herdr {key} unavailable")
            field(pane, key, "result.pane", expected)
        self.caller = caller
        self.workspace = pane["workspace_id"]

    def call(self, *args, **kwargs):
        try:
            return herdr.invoke("local", *args, server=self.session, **kwargs)
        except LbError as exc:
            refuse(f"Herdr {' '.join(args[:2])}: {exc.message}")

    def get(self, kind, pane):
        return object_at(self.call(kind, "get", pane), "result", kind)

    def target(self, receipt):
        target = creation(receipt, self.workspace)
        if target["pane_id"] == self.caller:
            refuse("creation receipt names the calling pane")
        return target

    def selection(self):
        snapshot = object_at(self.call("api", "snapshot"), "result", "snapshot")
        return {
            key: field(snapshot, "focused_" + key, "result.snapshot")
            for key in LOCATION
        }

    def inspect(self, target, cwd, runtime, session_id=None):
        pane_id = target["pane_id"]
        pane = self.get("pane", pane_id)
        agent = {}
        if runtime is None:
            match_pane(pane, "result.pane", target, cwd)
            if pane.get("agent") is not None:
                refuse("result.pane.agent already present. Inspect before launch.")
            identity, gap = None, None
        else:
            agent = self.get("agent", pane_id)
            identity, gap = live_identity(pane, agent, target, cwd, runtime)
        if session_id is not None and identity != session_id:
            refuse("native session changed or disappeared. Inspect the existing pane.")
        visible = self.call("pane", "read", pane_id, "--source", "visible", raw=True)
        position = [
            (record.get("agent_status"), record.get("state_change_seq"))
            for record in (pane, agent)
        ]
        evidence = [self.socket, target, cwd, runtime, identity, position, visible]
        token = hashlib.sha256(
            json.dumps(evidence, sort_keys=True).encode()
        ).hexdigest()
        return identity, gap, visible, token

    def turn(self, target, cwd, runtime, token, session_id, context, timeout):
        pane = target["pane_id"]
        if context is None and runtime != "codex":
            refuse("neutral startup requires a newly launched Codex pane")
        before = self.call(
            "agent", "read", pane, "--source", "recent-unwrapped", raw=True
        )
        marker = "READY-" + secrets.token_hex(8)
        if context is None and re.search(
            r"Reply with only READY-[0-9a-f]{16} on its own line", before
        ):
            refuse("prior neutral startup visible. Reconcile the original turn.")
        if marker in before or (context is not None and marker in context):
            refuse("confirmation marker already present")
        if context is None:
            message = f"Reply with only {marker} on its own line, then wait."
        else:
            message = (
                f"{context}\n\nWait for the operator before doing work. Briefly restate "
                "the task, progress, matters for guidance, and constraints. "
                f"Print {marker} on its own line."
            )
        identity, gap, _, current = self.inspect(target, cwd, runtime, session_id)
        if current != token:
            refuse("input observation changed. Recheck the existing pane.")
        if (context is None) != (identity is None):
            refuse(
                "native identity does not match the requested turn. Recheck the existing pane."
            )
        try:
            receipt = self.call(
                "agent",
                "prompt",
                pane,
                message,
                "--wait",
                "--timeout",
                str(timeout * 1000),
                mutation=True,
                process_timeout=timeout + 5,
            )
            result = object_at(receipt, "result")
            field(result, "type", "result", "agent_prompted")
            prompted = object_at(receipt, "result", "agent")
            for key, value in target.items():
                field(prompted, key, "result.agent", value)
            after = self.call(
                "agent", "read", pane, "--source", "recent-unwrapped", raw=True
            )
            reply = assistant_reply(before, after, marker, neutral=context is None)
            identity, _, visible, current = self.inspect(
                target, cwd, runtime, session_id
            )
            if identity is None:
                refuse("native session ID still unavailable after the reply")
        except LbError as exc:
            initial = f" Initial evidence: {gap}." if gap else ""
            refuse(
                f"Turn attempted in {pane}.{initial} {exc.message} "
                "Read back this turn before any further submission."
            )
        return identity, gap, reply, visible, current

    def enter(self, target, cwd, runtime, token, session_id, start):
        def verify():
            _, _, visible, current = self.inspect(target, cwd, runtime, session_id)
            if current != token:
                refuse(
                    "input observation changed. Recheck the existing pane before entry"
                )
            return visible

        verify()
        current = self.selection()
        if current != start:
            visible = verify()
            return "manual", self.selection(), visible
        try:
            receipt = self.call("agent", "focus", target["pane_id"], mutation=True)
            object_at(receipt, "result")
            _, _, visible, _ = self.inspect(target, cwd, runtime, session_id)
            actual = self.selection()
            if any(actual[key] != target[key] for key in LOCATION):
                refuse(f"focus readback selected {actual}")
        except LbError as exc:
            try:
                actual = self.selection()
                selected = " ".join(actual.values())
            except LbError:
                selected = "unavailable"
            try:
                self.inspect(target, cwd, runtime, session_id)
                readiness = "Original target still present. Recheck visible input for manual entry."
            except LbError as readback:
                readiness = readback.message
            refuse(
                f"Automatic entry unverified in {target['pane_id']}. {exc.message}. "
                f"Selection: {selected}. {readiness}"
            )
        return "focused", actual, visible
