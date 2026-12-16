"""Durable Captain admission and explicit operator-guidance recovery."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

from logbook_cli import records
from logbook_cli.adapters import herdr
from logbook_cli.document import EXIT_REFUSED, LbError, safe_path
from logbook_cli.repository import require_synced, sync_document
from logbook_cli.services import task_coordination, tasks

STATE = "lb-guidance-handoffs.json"
SIGNERS = "lb-guidance-admiral-signers"
NAMESPACE = "lbkit-guidance-return"
FOCUS_FIELDS = ("workspace_id", "tab_id", "pane_id")
REPORT_FIELDS = ("guidance", "actions_taken", "decisions", "remaining_work", "sources")


def refuse(message):
    raise LbError(message, EXIT_REFUSED)


def authority(root):
    """Resolve every linked worktree to the same repository admission authority."""
    path = Path(root).resolve(strict=True)
    result = subprocess.run(
        [
            "git",
            "-C",
            str(path),
            "rev-parse",
            "--path-format=absolute",
            "--git-common-dir",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return Path(result.stdout.strip()).resolve(strict=True)
    if any((parent / ".git").exists() for parent in (path, *path.parents)):
        refuse("cannot resolve the shared Captain authority")
    return path


@contextmanager
def serialized(root):
    base = authority(root)
    descriptor = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            refuse("Captain admission busy; retry after the running CLI operation")
        yield base
    finally:
        os.close(descriptor)


def trusted_file(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o022
        ):
            refuse("guidance authority file must be owner-controlled")
        return stream.read()


def valid_identity(value):
    keys = {"server", "socket", "session_id", "runtime"}
    return (
        isinstance(value, dict)
        and set(value) == keys
        and all(isinstance(item, str) and item.strip() for item in value.values())
    )


def load(base):
    try:
        raw = trusted_file(base / STATE)
    except FileNotFoundError:
        return {}
    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError
        active = set()
        for key, entry in value.items():
            if (
                not isinstance(entry, dict)
                or key != entry["id"]
                or not valid_identity(entry["captain"])
                or entry["phase"]
                not in {"focus_pending", "held", "recovering", "released"}
                or not isinstance(entry["id"], str)
            ):
                raise ValueError
            if entry["phase"] != "released":
                claimant = identity_key(entry["captain"])
                if claimant in active:
                    raise ValueError
                active.add(claimant)
        return value
    except (KeyError, ValueError, TypeError):
        refuse("Captain guidance state is invalid; advancement held")


def save(base, state):
    path = base / f".{STATE}.{uuid.uuid4().hex}"
    try:
        with os.fdopen(
            os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
        ) as out:
            json.dump(state, out, sort_keys=True)
            out.flush()
            os.fsync(out.fileno())
        os.replace(path, base / STATE)
        fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        path.unlink(missing_ok=True)


def identity_key(identity):
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def server_identity(server):
    status = herdr.invoke("local", "status", "--json", server=server)
    value = status.get("server", {})
    socket = value.get("socket")
    if (
        value.get("running") is not True
        or value.get("compatible") is not True
        or value.get("session") != server
        or not isinstance(socket, str)
        or not socket
    ):
        refuse("cannot verify the local Herdr server scope")
    return {"server": server, "socket": str(Path(socket).resolve())}


def live_agent(server, pane_id):
    pane = (
        herdr.invoke("local", "pane", "get", pane_id, server=server)
        .get("result", {})
        .get("pane", {})
    )
    agent = (
        herdr.invoke("local", "agent", "get", pane_id, server=server)
        .get("result", {})
        .get("agent", {})
    )
    session, _ = herdr.session_identity(pane, agent)
    name = agent.get("name") or agent.get("agent_name") or agent.get("agent")
    if (
        not session
        or not name
        or not agent.get("agent")
        or pane.get("pane_id") != pane_id
    ):
        refuse("cannot verify the native agent session")
    return pane, {
        "agent_id": name,
        "session_id": session,
        "runtime": agent.get("agent"),
    }


def require_caller_process(server, pane_id):
    result = herdr.invoke(
        "local", "pane", "process-info", "--pane", pane_id, server=server
    )
    process = result.get("result", {}).get("process_info", {})
    shell = process.get("shell_pid")
    if process.get("pane_id") != pane_id or type(shell) is not int or shell <= 1:
        refuse("cannot verify the calling pane's process")
    try:
        processes = subprocess.run(
            ["ps", "-axo", "pid=,ppid="],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        parents = dict(
            tuple(map(int, line.split())) for line in processes.stdout.splitlines()
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        refuse("cannot verify the calling process ancestry")
    pid = os.getpid()
    seen = set()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        if pid == shell:
            return
        parent = parents.get(pid, 0)
        if parent == pid:
            break
        pid = parent
    refuse("calling process does not belong to the claimed Herdr pane")


def caller():
    pane_id = os.environ.get("HERDR_PANE_ID")
    server = os.environ.get("HERDR_SESSION")
    if os.environ.get("HERDR_ENV") != "1" or not pane_id or not server:
        refuse("a managed local Herdr caller with explicit server and pane is required")
    scope = server_identity(server)
    require_caller_process(server, pane_id)
    pane, identity = live_agent(server, pane_id)
    for field in ("workspace_id", "tab_id"):
        if not pane.get(field) or pane[field] != os.environ.get(
            "HERDR_" + field.upper()
        ):
            refuse("caller native workspace or tab could not be verified")
    return scope | {
        "session_id": identity["session_id"],
        "runtime": identity["runtime"],
    }


def active_for(state, identity):
    return next(
        (
            entry
            for entry in state.values()
            if entry["captain"] == identity and entry["phase"] != "released"
        ),
        None,
    )


def guard(base):
    state = load(base)
    if any(entry["phase"] != "released" for entry in state.values()):
        identity = caller()
        entry = active_for(state, identity)
        if entry:
            refuse(f"Captain advancement held by guidance handoff {entry['id']}")


def snapshot(server):
    result = herdr.invoke("local", "api", "snapshot", server=server)
    value = result.get("result", {}).get("snapshot")
    if not isinstance(value, dict):
        refuse("Herdr selection readback unavailable")
    return value


def verify_target(scope, target):
    if server_identity(scope["server"]) != {
        key: scope[key] for key in ("server", "socket")
    }:
        refuse("Herdr server scope changed")
    pane, live = live_agent(scope["server"], target["pane_id"])
    if any(pane.get(field) != target[field] for field in FOCUS_FIELDS):
        refuse("Sailor workspace, tab or pane changed")
    if any(live.get(field) != target[field] for field in ("agent_id", "session_id")):
        refuse("Sailor native identity changed")


def selected(scope, target):
    verify_target(scope, target)
    value = snapshot(scope["server"])
    return all(value.get("focused_" + field) == target[field] for field in FOCUS_FIELDS)


def focus(scope, target):
    if selected(scope, target):
        return True
    herdr.invoke(
        "local",
        "agent",
        "focus",
        target["pane_id"],
        server=scope["server"],
        mutation=True,
        raw=True,
    )
    return selected(scope, target)


def confirmed_fields(value, names):
    if not isinstance(value, dict) or set(value) != set(names):
        refuse("missing or unexpected handoff evidence fields")
    for key in names:
        records.single_line(value[key], key)


def public(entry):
    return {key: value for key, value in entry.items() if key != "signer_digest"}


def current(base, handoff_id):
    state = load(base)
    entry = state.get(handoff_id)
    if entry is None:
        refuse("handoff is unknown or superseded")
    return state, entry


def start(root, base, log, task_id, binding_id, token, initialized):
    captain = caller()
    state = load(base)
    if active_for(state, captain):
        refuse("Captain already has an active guidance handoff")
    confirmed_fields(
        initialized, ("task", "progress", "questions", "constraints", "sailor_receipt")
    )
    doc, _ = require_synced(root, log, task_id)
    from logbook_cli import execution

    path, raw, value = execution.read(doc)
    execution.require_token(doc, path, raw, token)
    if any(op["outcome"] == "unknown" for op in value["operations"]):
        refuse("reconcile the run's unknown transport effects before handoff")
    view = task_coordination.show(root, log, task_id)
    runtime = view["runtime"]
    binding = runtime["execution_bindings"].get(binding_id)
    if binding is None or runtime["current_binding_id"] != binding_id:
        refuse("only the current Sailor binding can receive guidance focus")
    target = task_coordination.native_binding(binding)
    if target["machine"] != "local" or target["server"] != captain["server"]:
        refuse("guidance focus requires a local Sailor in the same Herdr server")
    verify_target(captain, target)
    context = {
        name: initialized[name]
        for name in ("task", "progress", "questions", "constraints")
    }
    receipt = f"GUIDANCE-READY {identity_key(context)} {initialized['sailor_receipt']}"
    output = herdr.invoke(
        "local",
        "pane",
        "read",
        target["pane_id"],
        "--source",
        "recent-unwrapped",
        "--lines",
        "60",
        server=target["server"],
        raw=True,
    )
    if receipt not in {line.strip() for line in output.splitlines()}:
        refuse("designated Sailor initialization readback is missing")
    if target["session_id"] == captain["session_id"]:
        refuse("Captain and Sailor must be distinct sessions")
    signers = trusted_file(base / SIGNERS)
    if not signers.strip():
        refuse("an operator-controlled Admiral signer must be enrolled")
    entry = {
        "id": uuid.uuid4().hex,
        "captain": captain,
        "phase": "focus_pending",
        "log": str(doc.path),
        "task_id": task_id,
        "binding_id": binding_id,
        "sailor": target,
        "initialization": initialized,
        "signer_digest": hashlib.sha256(signers).hexdigest(),
    }
    state[entry["id"]] = entry
    save(base, state)
    try:
        confirmed = focus(captain, target)
    except (LbError, OSError):
        refuse(
            f"focus unconfirmed; Captain remains held by guidance handoff {entry['id']}"
        )
    if not confirmed:
        refuse(
            f"focus unconfirmed; Captain remains held by guidance handoff {entry['id']}"
        )
    entry["phase"] = "held"
    save(base, state)
    return public(entry)


def challenge(entry):
    return json.dumps(
        {
            key: entry[key]
            for key in ("id", "captain", "log", "task_id", "binding_id", "sailor")
        }
        | {"operation": NAMESPACE},
        sort_keys=True,
        separators=(",", ":"),
    )


def admit_return(root, base, handoff_id, signature_file):
    state, entry = current(base, handoff_id)
    if entry["phase"] not in {"held", "focus_pending"}:
        refuse("handoff does not accept a new Admiral return")
    scope = entry["captain"]
    if server_identity(scope["server"]) != {
        key: scope[key] for key in ("server", "socket")
    }:
        refuse("Admiral return server scope is unavailable")
    if entry["phase"] == "focus_pending" and not selected(
        entry["captain"], entry["sailor"]
    ):
        refuse("unknown Sailor focus must be reconciled before accepting return")
    signers = trusted_file(base / SIGNERS)
    if hashlib.sha256(signers).hexdigest() != entry["signer_digest"]:
        refuse("Admiral signer enrollment changed during handoff")
    signature = safe_path(
        Path(root).resolve(), signature_file, field="--signature-file"
    )
    signature_bytes = signature.read_bytes()
    with tempfile.TemporaryDirectory(dir=base) as temp:
        signers_copy = Path(temp) / "allowed_signers"
        signature_copy = Path(temp) / "return.sig"
        signers_copy.write_bytes(signers)
        signature_copy.write_bytes(signature_bytes)
        try:
            result = subprocess.run(
                [
                    "ssh-keygen",
                    "-Y",
                    "verify",
                    "-f",
                    str(signers_copy),
                    "-I",
                    "admiral",
                    "-n",
                    NAMESPACE,
                    "-s",
                    str(signature_copy),
                ],
                input=challenge(entry).encode(),
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            refuse("Admiral signature verification is unavailable")
    if result.returncode != 0:
        refuse("Admiral return signature could not be verified for this handoff")
    entry["phase"] = "recovering"
    entry["return_signature_digest"] = hashlib.sha256(signature_bytes).hexdigest()
    save(base, state)
    return public(entry)


def finish_recovery(root, base, handoff_id, report):
    state, entry = current(base, handoff_id)
    if caller() != entry["captain"]:
        refuse("only the original Captain can finish this recovery")
    confirmed_fields(report, REPORT_FIELDS)
    if entry["phase"] == "released" and entry.get("recovery_report") == report:
        return public(entry)
    if entry["phase"] != "recovering":
        refuse("a verified Admiral return is required for recovery")
    log = entry["log"]
    from logbook_cli.repository import read_document
    from logbook_cli.task_identity import lookup

    doc = read_document(root, log)
    task, _, _ = lookup(doc, entry["task_id"])
    line = f"Guidance handoff {handoff_id} " + json.dumps(report, sort_keys=True)
    matches = [
        annotation
        for annotation in task.annotations
        if annotation.value.startswith(f"Guidance handoff {handoff_id} ")
    ]
    if matches and (len(matches) != 1 or matches[0].value != line):
        refuse("conflicting recovery report already exists")
    if not matches:
        tasks.note(root, log, task.stage, task.text, line, "Status", doc.token, False)
    sync_document(root, log, False)
    _, readback = require_synced(root, log, entry["task_id"])
    if sum(item.value == line for item in readback.annotations) != 1:
        refuse("synchronized recovery report could not be read back")
    entry["phase"] = "released"
    entry["recovery_report"] = report
    save(base, state)
    return public(entry)
