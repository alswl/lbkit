"""Native evidence for the local guidance conversation."""

import errno
import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
from contextlib import contextmanager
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


def attempt_anchor(root):
    root = Path(root).resolve(strict=True)
    git = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "rev-parse",
            "--path-format=absolute",
            "--show-toplevel",
            "--git-common-dir",
        ],
        env={
            **{
                key: value
                for key, value in os.environ.items()
                if not key.startswith("GIT_")
            },
            "GIT_CEILING_DIRECTORIES": str(root.parent),
            "LC_ALL": "C",
        },
        capture_output=True,
        text=True,
        timeout=5,
    )
    if git.returncode == 0:
        top, common = map(Path, git.stdout.splitlines())
        if top != root or not common.is_absolute():
            refuse("Guidance storage requires the consumer repository root.")
        return common.resolve(strict=True)
    if (
        git.returncode == 128
        and git.stderr.startswith("fatal: not a git repository")
        and not os.path.lexists(root / ".git")
    ):
        return root / ".lbkit"
    refuse(f"Cannot resolve the consumer Git common directory. {RECOVERY}")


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


@contextmanager
def attempt_lock(root, socket, target):
    """Lock the stable repository directory, never the removable state directory."""
    try:
        anchor = attempt_anchor(root)
        fd = os.open(anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            require_private(os.fstat(fd), stat.S_ISDIR, shared_read=True)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                refuse(
                    f"Another guidance operation is active in this repository. {RECOVERY}"
                )
            directory = anchor / "lbkit-guidance-seat"
            if os.path.lexists(directory):
                require_private(directory.lstat(), stat.S_ISDIR)
            key = [machine_id(), socket, *(target[name] for name in TARGET)]
            yield directory / attempt_name(key), key
        finally:
            os.close(fd)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        refuse(
            f"Guidance attempt record unavailable ({type(exc).__name__}). {RECOVERY}"
        )


def attempt_name(key):
    digest = hashlib.sha256(json.dumps(key).encode()).hexdigest()
    return f"{digest}.json"


def load_attempt(path, *, canonical=False):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require_private(info, stat.S_ISREG)
        if info.st_nlink != 1 or info.st_size > 65536:
            refuse(f"Invalid guidance attempt record. {RECOVERY}")
        raw = stream.read(65537)
    try:
        record = json.loads(raw)
    except RecursionError:
        refuse(f"Invalid guidance attempt record. {RECOVERY}")
    stages = record.get("stages") if isinstance(record, dict) else None
    if (
        not isinstance(stages, dict)
        or not stages
        or (
            canonical
            and (
                set(record) != {"target", "stages"}
                or json.dumps(record).encode() != raw
            )
        )
        or any(
            stage not in ("neutral", "context", "legacy") or type(confirmed) is not bool
            for stage, confirmed in stages.items()
        )
    ):
        refuse(f"Invalid guidance attempt record. {RECOVERY}")
    return record["target"], stages, info


def read_attempt(path, key):
    record = load_attempt(path)
    if record is None:
        return {}
    observed, stages, _ = record
    if observed != key:
        refuse(f"Invalid guidance attempt record. {RECOVERY}")
    return stages


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_attempt(path, key, stages):
    try:
        path.parent.mkdir(mode=0o700)
    except FileExistsError:
        require_private(path.parent.lstat(), stat.S_ISDIR)
    else:
        sync_directory(path.parent.parent)
    staging = path.with_suffix(".tmp")
    fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump({"target": key, "stages": stages}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staging, path)
        sync_directory(path.parent)
    finally:
        staging.unlink(missing_ok=True)


@contextmanager
def prompt_attempt(
    root, socket, target, receipt, neutral, prepare=None, inventory=None
):
    """Persist one claim per target and phase before sending to Herdr."""
    phase = "neutral" if neutral else "context"
    with attempt_lock(root, socket, target) as (path, key):
        if os.path.lexists(path.with_suffix(".tmp")):
            refuse(f"Interrupted guidance record publication. {RECOVERY}")
        stored = read_attempt(path, key)
        stages = legacy_attempts(receipt) | stored
        if stages != stored:
            write_attempt(path, key, stages)
        if False in stages.values():
            refuse(f"Unresolved guidance attempt for this target. {RECOVERY}")
        if phase in stages or "context" in stages:
            refuse(f"Guidance phase already submitted for this target. {RECOVERY}")
        evidence = prepare("neutral" in stages) if prepare is not None else None
        stages[phase] = False
        write_attempt(path, key, stages)
        yield evidence
        stages[phase] = True
        write_attempt(path, key, stages)
        if inventory is not None:
            sweep_confirmed(path, key, inventory)


def sweep_confirmed(current, key, inventory):
    """Best-effort retirement while the caller holds the repository lock."""
    candidates = []
    try:
        for path in current.parent.iterdir():
            if path == current or not re.fullmatch(r"[0-9a-f]{64}\.json", path.name):
                continue
            try:
                record = load_attempt(path, canonical=True)
                if record is None:
                    continue
                owned, stages, info = record
                if (
                    not isinstance(owned, list)
                    or len(owned) != len(key)
                    or owned[:3] != key[:3]
                    or stat.S_IMODE(info.st_mode) != 0o600
                    or not set(stages) <= {"neutral", "context"}
                    or not all(stages.values())
                    or path.name != attempt_name(owned)
                    or os.path.lexists(path.with_suffix(".tmp"))
                ):
                    continue
                target = dict(zip(TARGET, owned[2:], strict=True))
                validate_inventory_target(target)
                candidates.append((path, target, info))
            except (LbError, OSError, ValueError):
                continue
        if not candidates:
            return
        panes = inventory()
    except (LbError, OSError, ValueError, RecursionError):
        return

    terminals = {pane["terminal_id"] for pane in panes.values()}
    removed = False
    for path, target, info in candidates:
        if target["pane_id"] in panes or target["terminal_id"] in terminals:
            continue
        try:
            latest = path.lstat()
            if (
                os.path.samestat(latest, info)
                and latest.st_ctime_ns == info.st_ctime_ns
                and not os.path.lexists(path.with_suffix(".tmp"))
            ):
                path.unlink()
                removed = True
        except OSError:
            continue
    if removed:
        try:
            sync_directory(current.parent)
        except OSError:
            pass


def validate_inventory_target(target):
    for name in TARGET:
        value = field(target, name, "pane inventory identity")
        if any(
            character.isspace() or not character.isprintable() for character in value
        ):
            refuse("Invalid pane inventory identity.")
    herdr.validate_binding(
        {
            **{name: target[name] for name in LOCATION},
            "observed_at": "2000-01-01T00:00:00Z",
        }
    )


def retire_attempt(root, socket, target, verify_terminal_lost, reconciled):
    """Clean only this target after checking the original terminal is gone."""
    with attempt_lock(root, socket, target) as (path, key):
        stages = read_attempt(path, key)
        staging = path.with_suffix(".tmp")
        staged = read_attempt(staging, key)
        recorded = bool(stages or staged)
        if not recorded and not path.parent.is_dir():
            return False
        if (staged or False in stages.values()) and not reconciled:
            refuse(
                f"Reconcile the interrupted guidance attempt before retirement. {RECOVERY}"
            )
        verify_terminal_lost()
        if staged:
            staging.unlink()
        if stages:
            path.unlink()
        if recorded:
            sync_directory(path.parent)
        try:
            path.parent.rmdir()
        except OSError as exc:
            if exc.errno != errno.ENOTEMPTY:
                raise
        else:
            sync_directory(path.parent.parent)
        return recorded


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
        self.caller_identity = {name: pane.get(name) for name in TARGET}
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
        self,
        target,
        cwd,
        runtime,
        token,
        session_id,
        context,
        timeout,
        *,
        root,
        receipt_path,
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
            root,
            self.socket,
            target,
            receipt_path,
            context is None,
            prepare,
            inventory=lambda: self.retirement_inventory(target),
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

    def retirement_inventory(self, target):
        # Read all workspaces so a terminal moved out of this workspace remains visible.
        response = self.call("pane", "list", process_timeout=2)
        result = object_at(response, "result")
        if (
            set(response) != {"id", "result"}
            or set(result) != {"type", "panes"}
            or response.get("id") != "cli:pane:list"
            or result.get("type") != "pane_list"
        ):
            refuse("Unexpected Herdr pane inventory response.")
        panes = result.get("panes")
        if not isinstance(panes, list):
            refuse("Cannot verify the live pane inventory for retirement.")
        identities = {}
        terminals = set()
        for pane in panes:
            if not isinstance(pane, dict):
                refuse("Cannot verify the live pane inventory for retirement.")
            validate_inventory_target(pane)
            pane_id, terminal = pane["pane_id"], pane["terminal_id"]
            if pane_id in identities or terminal in terminals:
                refuse(
                    "Duplicate pane or terminal in the live inventory for retirement."
                )
            identities[pane_id] = {name: pane[name] for name in TARGET}
            terminals.add(terminal)
        if (
            identities.get(self.caller) != self.caller_identity
            or identities.get(target["pane_id"]) != target
            or target["workspace_id"] != self.workspace
        ):
            refuse(
                "Calling pane or current target missing from the verified workspace inventory."
            )
        return identities

    def retire(self, root, target, reconciled):
        def verify_terminal_lost():
            result = object_at(self.call("api", "snapshot"), "result", "snapshot")
            panes = result.get("panes")
            if not isinstance(panes, list) or not panes:
                refuse("Cannot verify the live pane inventory for retirement.")
            terminals = {}
            for pane in panes:
                if not isinstance(pane, dict):
                    refuse("Cannot verify the live pane inventory for retirement.")
                pane_id = field(pane, "pane_id", "result.snapshot.panes")
                if pane_id in terminals:
                    refuse("Duplicate pane in the live inventory for retirement.")
                terminals[pane_id] = field(pane, "terminal_id", "result.snapshot.panes")
            if self.caller not in terminals:
                refuse("Calling pane missing from the live inventory for retirement.")
            if target["terminal_id"] in terminals.values():
                refuse(
                    "Original guidance terminal is still present. Keep its attempt record."
                )

        return retire_attempt(
            root, self.socket, target, verify_terminal_lost, reconciled
        )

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
