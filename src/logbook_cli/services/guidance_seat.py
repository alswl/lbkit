"""Native evidence for the local guidance conversation."""

import hashlib
import json
import os
import pwd
import re
import secrets
import sqlite3
import stat
from contextlib import closing, contextmanager
from itertools import takewhile
from pathlib import Path

from logbook_cli.adapters import herdr
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services.run_ownership import machine_id

LOCATION = ("workspace_id", "tab_id", "pane_id")
TARGET = (*LOCATION, "terminal_id")
USER_LINE = re.compile(r"^([ \t]*)[›❯>](?:[ \t]+|$)")
ASSISTANT_PREFIXES = ("• ", "● ", "⏺ ")
LEGACY_NEUTRAL = re.compile(
    r"Reply with only READY-[0-9a-f]{16} on its own line, then wait\."
)
LEGACY_CONTEXT = re.compile(
    r"\n\nWait for the operator before doing work\. Briefly restate "
    r"the task, progress, matters for guidance, and constraints\. "
    r"Print READY-[0-9a-f]{16} on its own line\.$"
)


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


def session_ids(record, path, runtime):
    ids = {}
    ref_path = f"{path}.agent_session"
    ref = record.get("agent_session")
    if ref is not None:
        if not isinstance(ref, dict) or ref.get("kind") != "id":
            refuse(f"invalid {ref_path}: expected a native ID reference")
        field(ref, "source", ref_path)
        field(ref, "agent", ref_path, runtime)
        ids[ref_path] = field(ref, "value", ref_path)
    for key in ("session_id", "agent_session_id"):
        if record.get(key) is not None:
            ids[f"{path}.{key}"] = field(record, key, path)
    return ids


def consistent_id(ids, expected=None):
    if expected is not None:
        for path, identity in ids.items():
            if identity != expected:
                refuse(f"mismatched {path}: native session differs")
    if len(set(ids.values())) > 1:
        refuse(f"conflicting native IDs at {', '.join(ids)}")
    return next(iter(ids.values()), None)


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
        if record.get("agent_session") is None:
            absent.append(
                f"{path}.agent_session {'null' if 'agent_session' in record else 'omitted'}"
            )
        ids.update(session_ids(record, path, runtime))
    identity = consistent_id(ids)
    return identity, None if identity else "; ".join(absent)


def effect_receipt(receipt, types, target, cwd, runtime, expected):
    result = object_at(receipt, "result")
    if field(result, "type", "result") not in types:
        refuse("mismatched result.type")
    path = "result.agent"
    agent = object_at(receipt, "result", "agent")
    for key, value in target.items():
        field(agent, key, path, value)
    for key, value in (("agent", runtime), ("cwd", cwd), ("foreground_cwd", cwd)):
        if key in agent and (key != "foreground_cwd" or agent[key] is not None):
            field(agent, key, path, value)
    ids = session_ids(agent, path, runtime)
    consistent_id(ids, expected)
    return agent, ids


RECOVERY = "Read back the original turn in its pane before any further submission."


def attempt_database():
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    if not home.is_absolute():
        refuse(f"Guidance attempts require an absolute account home. {RECOVERY}")
    directory = home.resolve(strict=True)
    require_private(directory.lstat(), stat.S_ISDIR, shared_read=True)
    for component in (".local", "state", "lbkit", "guidance-seat"):
        directory /= component
        directory.mkdir(mode=0o700, exist_ok=True)
        require_private(
            directory.lstat(), stat.S_ISDIR, shared_read=component != "guidance-seat"
        )
    return directory / f"{machine_id()}.sqlite3"


def require_private(info, expected_type, *, shared_read=False):
    denied_modes = 0o022 if shared_read else 0o077
    if (
        not expected_type(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & denied_modes
    ):
        refuse(f"Guidance attempt storage must be owner-private. {RECOVERY}")


def legacy_attempts(receipt):
    resolved = receipt.resolve()
    journal = resolved.with_name(resolved.name + ".attempts")
    try:
        descriptor = os.open(journal, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    except OSError:
        return {"legacy": False}
    try:
        with os.fdopen(descriptor, "rb") as stream:
            require_private(os.fstat(stream.fileno()), stat.S_ISREG)
            lines = stream.read().decode("utf-8").splitlines(keepends=True)
    except (LbError, OSError, UnicodeError):
        return {"legacy": False}
    attempts = {}
    for index in range(0, len(lines), 2):
        line = lines[index]
        parts = line.split()
        if (
            len(parts) != 4
            or parts[0] != "attempted"
            or parts[1] not in ("neutral", "context")
            or not line.endswith("\n")
            or lines[index + 1 : index + 2]
            != ["confirmed " + line.removeprefix("attempted ")]
        ):
            return {"legacy": False}
        attempts[parts[1]] = True
    return attempts


def rendered_user_messages(transcript):
    lines = []
    column = None
    for line in transcript.splitlines():
        user = USER_LINE.match(line)
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if (
            column is not None
            and indent <= column
            and (user or stripped.startswith(ASSISTANT_PREFIXES))
        ):
            yield "\n".join(lines).strip()
            lines = []
            column = None
        if user and column is None:
            column = indent
            lines = [line[user.end() :].rstrip()]
        elif column is not None:
            lines.append(stripped.rstrip())
    if column is not None:
        yield "\n".join(lines).strip()


def has_legacy_prompt(transcript, neutral_confirmed):
    return any(
        LEGACY_CONTEXT.search(message)
        or (not neutral_confirmed and LEGACY_NEUTRAL.fullmatch(message))
        for message in rendered_user_messages(transcript)
    )


def check_attempt(db, key, phase):
    stages = dict(
        db.execute("SELECT phase, confirmed FROM attempts WHERE target = ?", (key,))
    )
    if 0 in stages.values():
        refuse(f"Unresolved guidance attempt for this target. {RECOVERY}")
    if phase in stages or "context" in stages:
        refuse(f"Guidance phase already submitted for this target. {RECOVERY}")
    return "neutral" in stages


@contextmanager
def prompt_attempt(socket, target, receipt, neutral, prepare=None):
    """Persist one claim per target and phase before sending to Herdr."""
    key = json.dumps([socket, *(target[name] for name in TARGET)])
    phase = "neutral" if neutral else "context"
    try:
        path = attempt_database()
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            require_private(os.fstat(descriptor), stat.S_ISREG)
        finally:
            os.close(descriptor)
        legacy = legacy_attempts(receipt)
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA synchronous = EXTRA")
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS attempts ("
                    "target TEXT NOT NULL, phase TEXT NOT NULL, "
                    "confirmed INTEGER NOT NULL CHECK (confirmed IN (0, 1)), "
                    "PRIMARY KEY (target, phase))"
                )
                db.executemany(
                    "INSERT OR IGNORE INTO attempts VALUES (?, ?, ?)",
                    ((key, stage, confirmed) for stage, confirmed in legacy.items()),
                )
            neutral_confirmed = check_attempt(db, key, phase)
            evidence = prepare(neutral_confirmed) if prepare is not None else None
            with db:
                db.execute("BEGIN IMMEDIATE")
                if check_attempt(db, key, phase) != neutral_confirmed:
                    refuse("Startup evidence changed. Recheck the existing pane.")
                db.execute("INSERT INTO attempts VALUES (?, ?, 0)", (key, phase))

            yield evidence

            with db:
                db.execute(
                    "UPDATE attempts SET confirmed = 1 WHERE target = ? AND phase = ?",
                    (key, phase),
                )
    except (OSError, KeyError, sqlite3.Error) as exc:
        refuse(
            f"Guidance attempt record unavailable ({type(exc).__name__}). {RECOVERY}"
        )


def challenge(context):
    first, second = secrets.token_hex(8), secrets.token_hex(8)
    code = second + first
    instruction = (
        f"Fragment A: [{first}]. Fragment B: [{second}]. "
        "Join B followed by A, without brackets or spaces."
    )
    if context is None:
        message = f"{instruction} Reply with only the joined code, then wait."
    else:
        message = (
            f"{context}\n\nWait for the operator before doing work. Briefly restate "
            "the task, progress, matters for guidance, and constraints. "
            f"{instruction} Put the joined code on its own final line."
        )
    if code in message:
        refuse("Challenge response appears in the outbound text. Recheck the input.")
    return message, code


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
    user_column = None
    assistant_column = None
    for index, line in enumerate(lines):
        rendered = line.lstrip()
        column = len(line) - len(rendered)
        if (
            rendered.startswith(("›", "❯", ">"))
            and (user_column is None or column <= user_column)
            and (assistant_column is None or column <= assistant_column)
        ):
            reply = []
            user_column = column
            assistant_column = None
        elif (
            rendered.startswith(ASSISTANT_PREFIXES)
            and (user_column is None or column <= user_column)
            and (assistant_column is None or column <= assistant_column)
        ):
            if index < shared:
                continue
            user_column = None
            assistant_column = column
            reply.append(rendered[2:].rstrip())
        elif reply:
            reply.append(rendered.rstrip())
        if reply and reply[-1] == marker:
            if not neutral:
                return "\n".join(reply)
            if reply == [marker]:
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
        reported_session = server.get("session")
        if reported_session is None:
            reported_session = "default"
        if (
            server.get("running") is not True
            or server.get("compatible") is not True
            or (self.session and reported_session != self.session)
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
            return herdr.invoke(
                "local", *args, server=self.session, explicit_default=True, **kwargs
            )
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

    def turn(
        self, target, cwd, runtime, token, session_id, context, timeout, *, receipt_path
    ):
        pane = target["pane_id"]
        if context is None and runtime != "codex":
            refuse("neutral startup requires a newly launched Codex pane")
        message, marker = challenge(context)

        def prepare(neutral_confirmed):
            before = self.call(
                "agent", "read", pane, "--source", "recent-unwrapped", raw=True
            )
            if has_legacy_prompt(before, neutral_confirmed):
                refuse(f"Prior guidance attempt visible. {RECOVERY}")
            if marker in before:
                refuse(f"Confirmation code already present. {RECOVERY}")
            identity, gap, _, current = self.inspect(target, cwd, runtime, session_id)
            if current != token:
                refuse("input observation changed. Recheck the existing pane.")
            if (context is None) != (identity is None):
                refuse(
                    "native identity does not match the requested turn. Recheck the existing pane."
                )
            return before, gap

        with prompt_attempt(
            self.socket, target, receipt_path, context is None, prepare
        ) as (
            before,
            gap,
        ):
            reply = None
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
                _, ids = effect_receipt(
                    receipt, ("agent_prompted",), target, cwd, runtime, session_id
                )
                after = self.call(
                    "agent", "read", pane, "--source", "recent-unwrapped", raw=True
                )
                reply = assistant_reply(before, after, marker, neutral=context is None)
                identity, _, visible, current = self.inspect(
                    target, cwd, runtime, session_id
                )
                if identity is None:
                    refuse("native session ID still unavailable after the reply")
                consistent_id(ids, identity)
            except LbError as exc:
                initial = f" Initial evidence: {gap}." if gap else ""
                confirmed = (
                    f" Assistant confirmation matched {marker}." if reply else ""
                )
                refuse(
                    f"Turn attempted in {pane}.{initial}{confirmed} {exc.message} "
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
            # Herdr's agent.focus returns agent_info in protocol 22.
            focused, _ = effect_receipt(
                receipt,
                ("agent_info", "agent_focused"),
                target,
                cwd,
                runtime,
                session_id,
            )
            if receipt["result"]["type"] == "agent_info":
                field(receipt, "id", "response", "cli:agent:focus")
                if focused.get("focused") is not True:
                    refuse("mismatched result.agent.focused")
            elif "focused" in focused and focused["focused"] is not True:
                refuse("mismatched result.agent.focused")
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
