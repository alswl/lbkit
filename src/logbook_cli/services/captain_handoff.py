"""Durable Captain admission and explicit operator-guidance recovery."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import pwd
import re
import stat
import subprocess
import tempfile
import uuid
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from pathlib import Path

from logbook_cli import execution, records, unified
from logbook_cli.adapters import herdr
from logbook_cli.document import EXIT_REFUSED, LbError, safe_path
from logbook_cli.repository import read_document, require_synced, sync_document
from logbook_cli.services import task_coordination, tasks
from logbook_cli.task_identity import criteria, lookup

STATE = "lb-guidance-handoffs.json"
DELIVERY_PREFIX = "guidance-delivery-"
DELIVERY = ContextVar("guidance_delivery", default=None)
SIGNERS = "lb-guidance-admiral-signers"
NAMESPACE = "lbkit-guidance-return"
FOCUS_FIELDS = ("workspace_id", "tab_id", "pane_id")
REPORT_FIELDS = ("guidance", "actions_taken", "decisions", "remaining_work", "sources")


def refuse(message):
    raise LbError(message, EXIT_REFUSED)


def authority(*, create=False):
    """One private admission registry per local operator profile."""
    try:
        home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        refuse("Captain guidance requires a registered local operator account")
    if not home.is_absolute():
        refuse("Captain guidance requires an absolute account home")
    base = home.resolve(strict=True) / ".lbkit-guidance"
    if create and not base.exists():
        with home_lock(base.parent):
            base.mkdir(mode=0o700, exist_ok=True)
    try:
        info = base.lstat()
    except FileNotFoundError:
        return base
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        refuse(
            "Captain guidance authority must be a private owner-controlled directory"
        )
    return base


def acquire(descriptor, *, shared):
    try:
        mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        fcntl.flock(descriptor, mode | fcntl.LOCK_NB)
    except BlockingIOError:
        refuse("Captain admission busy; retry after the running CLI operation")


@contextmanager
def home_lock(home, *, shared=False):
    """Fence first activation without creating state for unused profiles."""
    descriptor = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        acquire(descriptor, shared=shared)
        yield
    finally:
        os.close(descriptor)


@contextmanager
def lock(base, name, *, shared=False):
    descriptor = os.open(
        base / name, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600
    )
    try:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            refuse("unsafe Captain admission lock")
        acquire(descriptor, shared=shared)
        yield
    finally:
        os.close(descriptor)


@contextmanager
def serialized():
    base = authority(create=True)
    with lock(base, "registry.lock"):
        yield base


def captain_lock(identity):
    return "captain-" + identity_key(identity) + ".lock"


@contextmanager
def delivery_scope(base, identity, enabled):
    if not enabled:
        yield
        return
    token = DELIVERY.set((base, identity))
    try:
        yield
    finally:
        DELIVERY.reset(token)


@contextmanager
def admission(*, track_delivery=False, local_edit=False):
    base = authority(create=track_delivery)
    if not base.exists():
        with home_lock(base.parent, shared=True):
            if not authority().exists():
                yield
                return
    if local_edit:
        with lock(base, "unattributed.lock", shared=True):
            if any(
                entry["phase"] != "released" for entry in durable_state(base).values()
            ):
                refuse("Local edit held by guidance handoff")
            yield
        return
    try:
        identity = caller()
    except (LbError, OSError):
        # Fence previously admitted unattributed work before activating a hold.
        with lock(base, "unattributed.lock", shared=True):
            if any(
                entry["phase"] != "released" for entry in durable_state(base).values()
            ):
                refuse(
                    "Captain identity unavailable while a guidance handoff is active"
                )
            with delivery_scope(base, None, track_delivery):
                yield
    else:
        with lock(base, captain_lock(identity)):
            entry = active_for(durable_state(base, identity), identity)
            if entry:
                refuse(f"Captain advancement held by guidance handoff {entry['id']}")
            with delivery_scope(base, identity, track_delivery):
                yield


@contextmanager
def starting():
    base = authority(create=True)
    # Enrollment can create the directory while an earlier CLI holds the
    # pre-activation lane. Fence that lane even if enrollment already exists.
    with home_lock(base.parent):
        pass
    identity = caller()
    with (
        lock(base, captain_lock(identity)),
        lock(base, "unattributed.lock"),
        lock(base, "registry.lock"),
    ):
        yield base, identity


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


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sync_registry(base):
    try:
        sync_directory(base)
    except OSError as exc:
        raise LbError(
            "guidance registry durability unknown; retry after storage is available",
            EXIT_REFUSED,
        ) from exc


def durable_state(base, identity=None):
    state = load(base)
    if any(
        entry["phase"] == "released"
        and (identity is None or entry["captain"] == identity)
        for entry in state.values()
    ):
        # A failed publishing process may have made the replacement visible.
        # A successful directory sync is required before that release can be used.
        sync_registry(base)
    return state


def save(base, state, name=STATE):
    path = base / f".{name}.{uuid.uuid4().hex}"
    try:
        with os.fdopen(
            os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
        ) as out:
            json.dump(state, out, sort_keys=True)
            out.flush()
            os.fsync(out.fileno())
        os.replace(path, base / name)
        sync_registry(base)
    finally:
        path.unlink(missing_ok=True)


def record_delivery(doc, operation_id):
    """Index durable send intent before the adapter can have an external effect."""
    scope = DELIVERY.get()
    if scope is None:
        return
    base, captain = scope
    entry = {
        "captain": captain,
        "root": str(doc.root),
        "log": str(doc.path),
        "operation": operation_id,
    }
    name = DELIVERY_PREFIX + identity_key(entry) + ".json"
    save(base, entry, name)
    return base / name


def clear_recorded_delivery(path):
    if path is not None:
        with suppress(OSError):
            path.unlink(missing_ok=True)


def require_settled_deliveries(base, captain):
    resolved = []
    for path in sorted(base.glob(DELIVERY_PREFIX + "*.json")):
        try:
            item = json.loads(trusted_file(path))
            owner = item["captain"]
            if (
                set(item) != {"captain", "root", "log", "operation"}
                or (owner is not None and not valid_identity(owner))
                or path.name != DELIVERY_PREFIX + identity_key(item) + ".json"
                or any(
                    not isinstance(item[key], str) or not item[key]
                    for key in ("root", "log", "operation")
                )
            ):
                raise ValueError
        except (OSError, KeyError, ValueError, TypeError):
            refuse("Captain delivery index is unavailable or invalid")
        if owner is not None and owner != captain:
            continue
        doc = read_document(item["root"], item["log"], load_dependencies=False)
        journal, _, state = execution.read(doc)
        operations = [] if state is None else state["operations"]
        matches = [op for op in operations if op["id"] == item["operation"]]
        if len(matches) != 1 or matches[0]["outcome"] not in {
            "submitted",
            "not_submitted",
        }:
            refuse(
                "reconcile an unresolved Captain delivery in an indexed run before handoff"
            )
        if journal is None:
            refuse("indexed delivery journal is unavailable")
        try:
            sync_directory(journal.parent)
        except OSError as exc:
            raise LbError(
                "indexed delivery journal durability is unknown", EXIT_REFUSED
            ) from exc
        resolved.append(path)
    for path in resolved:
        path.unlink()


def identity_key(identity):
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def server_identity(server):
    status = herdr.invoke("local", "status", "--json", server=server)
    value = status.get("server", {})
    socket = value.get("socket")
    if (
        value.get("running") is not True
        or value.get("compatible") is not True
        or (value.get("session") or "default") != server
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
    server = os.environ.get("HERDR_SESSION") or "default"
    if os.environ.get("HERDR_ENV") != "1" or not pane_id:
        refuse("a managed local Herdr caller with an explicit pane is required")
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
    terminal = pane.get("terminal_id")
    if (
        not isinstance(terminal, str)
        or not terminal
        or target.get("terminal_id", terminal) != terminal
    ):
        refuse("Sailor native terminal identity changed or is unavailable")
    return terminal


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


def task_authority(doc, task_id):
    """Capture the Task and execution authority without pinning passive observations."""
    task, _, _ = lookup(doc, task_id)
    _, run = unified.locate(doc.root, doc.path, required=True)
    state = run["execution"]
    runtime = state["tasks"].get(task_id, task_coordination.initial_runtime())
    binding_id = runtime["current_binding_id"]
    binding = runtime["execution_bindings"].get(binding_id)
    if binding_id is not None and binding is None:
        refuse("current Task binding is unavailable")
    return {
        "run_id": run["identity"]["run_id"],
        "task_criteria": criteria(task),
        "human_owned": task.human,
        "assignment_revision": runtime["assignment_revision"],
        "assignee": runtime["assignee"],
        "binding_id": binding_id,
        "binding_digest": identity_key(binding) if binding is not None else None,
        "execution_authority": identity_key(
            {
                "captain": state.get("captain"),
                "advancement": state.get("advancement"),
                "facts": [
                    fact
                    for fact in state["facts"]
                    if fact["kind"] not in {"transport-resolution", "business-action"}
                ],
            }
        ),
    }


def recovery_proposal(entry, basis):
    if basis is not None:
        records.single_line(basis, "recovery_basis")
    if entry["phase"] not in {"held", "focus_pending", "recovering"}:
        refuse("handoff does not accept a new Admiral return")
    if entry["phase"] == "recovering" and basis is None:
        refuse("continuing recovery requires a freshly signed recovery basis")
    # A failed prior sync cannot prevent renewed authorization. The final
    # release still requires a fresh, synchronized Task record.
    doc = read_document(entry["root"], entry["log"])
    authority = task_authority(doc, entry["task_id"])
    if basis is None and authority != entry.get("start_authority"):
        refuse(
            "Task authority changed or was not pinned; obtain a signed recovery basis"
        )
    previous = entry.get("recovery_authorization", {})
    expected_run = (entry.get("start_authority") or previous.get("authority", {})).get(
        "run_id"
    )
    if expected_run is None:
        # Pre-generation holds lack a Run ID. Require the retained original
        # binding before accepting a fresh signature against this Task.
        _, run = unified.locate(doc.root, doc.path, required=True)
        runtime = run["execution"]["tasks"].get(entry["task_id"], {})
        original = runtime.get("execution_bindings", {}).get(entry["binding_id"])
        recorded = {
            key: value for key, value in entry["sailor"].items() if key != "terminal_id"
        }
        if original is None or task_coordination.native_binding(original) != recorded:
            refuse("original handoff binding cannot be verified in this Run")
    if expected_run is not None and authority["run_id"] != expected_run:
        refuse("original handoff Run identity changed")
    return {
        "generation": previous.get("generation", 1 if basis is not None else 0) + 1,
        "prior_signature_digest": entry.get("return_signature_digest"),
        "authority": authority,
        "basis": basis,
    }


def require_recovery_authority(doc, entry, generation):
    authorization = entry.get("recovery_authorization")
    if authorization is None:
        refuse("recovery authority was not pinned; obtain a signed recovery basis")
    if authorization["generation"] != generation:
        refuse("recovery generation changed; use the latest signed generation")
    if task_authority(doc, entry["task_id"]) != authorization["authority"]:
        refuse("Task authority changed during recovery; obtain a signed recovery basis")
    return authorization


def start(root, base, captain, log, task_id, binding_id, token, initialized):
    state = load(base)
    if active_for(state, captain):
        refuse("Captain already has an active guidance handoff")
    require_settled_deliveries(base, captain)
    confirmed_fields(
        initialized, ("task", "progress", "questions", "constraints", "sailor_receipt")
    )
    doc, _ = require_synced(root, log, task_id)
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
    target["terminal_id"] = verify_target(captain, target)
    nonce = initialized["sailor_receipt"]
    if not re.fullmatch(r"[0-9a-f]{32}", nonce):
        refuse("Sailor receipt requires a fresh 32-digit lowercase hexadecimal nonce")
    if any(
        old.get("initialization", {}).get("sailor_receipt") == nonce
        for old in state.values()
    ):
        refuse("Sailor initialization receipt has already been consumed")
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
    verify_target(captain, target)
    if target["session_id"] == captain["session_id"]:
        refuse("Captain and Sailor must be distinct sessions")
    signers = trusted_file(base / SIGNERS)
    if not signers.strip():
        refuse("an operator-controlled Admiral signer must be enrolled")
    entry = {
        "id": uuid.uuid4().hex,
        "captain": captain,
        "phase": "focus_pending",
        "root": str(doc.root),
        "log": str(doc.path),
        "task_id": task_id,
        "binding_id": binding_id,
        "sailor": target,
        "initialization": initialized,
        "signer_digest": hashlib.sha256(signers).hexdigest(),
    }
    with unified.writer(doc.root, doc.path):
        fresh, _ = require_synced(root, log, task_id)
        fresh_path, fresh_raw, _ = execution.read(fresh)
        execution.require_token(fresh, fresh_path, fresh_raw, token)
        current_runtime = task_coordination.show(root, log, task_id)["runtime"]
        if (
            fresh.data != doc.data
            or current_runtime["current_binding_id"] != binding_id
            or current_runtime["execution_bindings"].get(binding_id) != binding
        ):
            refuse("Task or Sailor binding changed before focus")
        entry["start_authority"] = task_authority(fresh, task_id)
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
        entry["focus_confirmation"] = {
            field: target[field]
            for field in (*FOCUS_FIELDS, "terminal_id", "session_id")
        }
        save(base, state)
        return public(entry)


def challenge(entry, focus_loss_basis=None, recovery_basis=None, *, proposal=None):
    if focus_loss_basis is not None:
        records.single_line(focus_loss_basis, "focus_loss_basis")
    if proposal is None:
        proposal = recovery_proposal(entry, recovery_basis)
    return json.dumps(
        {
            key: entry[key]
            for key in (
                "id",
                "captain",
                "root",
                "log",
                "task_id",
                "binding_id",
                "sailor",
            )
        }
        | {"operation": NAMESPACE, "recovery_authorization": proposal}
        | (
            {"focus_loss_basis": focus_loss_basis}
            if focus_loss_basis is not None
            else {}
        ),
        sort_keys=True,
        separators=(",", ":"),
    )


def verify_terminal_lost(scope, target):
    panes = snapshot(scope["server"]).get("panes")
    if not isinstance(panes, list) or any(
        not isinstance(pane, dict)
        or not isinstance(pane.get("terminal_id"), str)
        or not pane["terminal_id"]
        for pane in panes
    ):
        refuse("cannot verify loss of the original Sailor terminal")
    if any(pane["terminal_id"] == target["terminal_id"] for pane in panes):
        refuse("original Sailor terminal is still present; reconcile its focus")


def admit_return(
    root, base, handoff_id, signature_file, focus_loss_basis=None, recovery_basis=None
):
    state, entry = current(base, handoff_id)
    scope = entry["captain"]
    if server_identity(scope["server"]) != {
        key: scope[key] for key in ("server", "socket")
    }:
        refuse("Admiral return server scope is unavailable")
    pending_focus = entry["phase"] == "focus_pending"
    if focus_loss_basis is not None:
        if not pending_focus:
            refuse("signed terminal-loss return applies only to unconfirmed focus")
        verify_terminal_lost(scope, entry["sailor"])
    elif pending_focus and not selected(scope, entry["sailor"]):
        refuse("unknown Sailor focus must be reconciled before accepting return")
    with unified.writer(Path(entry["root"]), Path(entry["log"])):
        proposal = recovery_proposal(entry, recovery_basis)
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
                    input=challenge(
                        entry, focus_loss_basis, proposal=proposal
                    ).encode(),
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                refuse("Admiral signature verification is unavailable")
        if result.returncode != 0:
            refuse("Admiral return signature could not be verified for this handoff")
        if focus_loss_basis is not None:
            entry["focus_loss_basis"] = focus_loss_basis
        elif pending_focus:
            entry["focus_confirmation"] = {
                field: entry["sailor"][field]
                for field in (*FOCUS_FIELDS, "terminal_id", "session_id")
            }
        previous = entry.get("recovery_authorization")
        if previous is not None:
            entry.setdefault("superseded_recovery", []).append(
                {**previous, "signature_digest": entry["return_signature_digest"]}
            )
        entry["phase"] = "recovering"
        entry["recovery_authorization"] = proposal
        entry["return_signature_digest"] = hashlib.sha256(signature_bytes).hexdigest()
        save(base, state)
        return public(entry)


def finish_recovery(base, handoff_id, report, generation=1):
    state, entry = current(base, handoff_id)
    if caller() != entry["captain"]:
        refuse("only the original Captain can finish this recovery")
    confirmed_fields(report, REPORT_FIELDS)
    if entry["phase"] == "released" and entry.get("recovery_report") == report:
        if entry.get("recovery_authorization", {}).get("generation", 1) != generation:
            refuse("recovery generation changed; use the latest signed generation")
        sync_registry(base)
        return public(entry)
    if entry["phase"] != "recovering":
        refuse("a verified Admiral return is required for recovery")
    root, log = entry["root"], entry["log"]
    doc = read_document(root, log)
    authorization = require_recovery_authority(doc, entry, generation)
    task, _, _ = lookup(doc, entry["task_id"])
    record = dict(report) | {"recovery_authority_digest": identity_key(authorization)}
    if authorization["basis"] is not None:
        record["signed_recovery_basis"] = authorization["basis"]
    if "focus_loss_basis" in entry:
        record["signed_focus_loss_basis"] = entry["focus_loss_basis"]
    prefix = f"Guidance handoff {handoff_id} generation {generation} "
    line = prefix + json.dumps(record, sort_keys=True)
    matches = [
        annotation
        for annotation in task.annotations
        if annotation.value.startswith(prefix)
    ]
    if matches and (len(matches) != 1 or matches[0].value != line):
        refuse("conflicting recovery report already exists")
    if not matches:
        tasks.note(root, log, task.stage, task.text, line, "Status", doc.token, False)
    sync_document(root, log, False)
    with unified.writer(doc.root, doc.path):
        fresh, readback = require_synced(root, log, entry["task_id"])
        require_recovery_authority(fresh, entry, generation)
        if sum(item.value == line for item in readback.annotations) != 1:
            refuse("synchronized recovery report could not be read back")
        entry["phase"] = "released"
        entry["recovery_report"] = report
        save(base, state)
        return public(entry)
