"""Task responsibility and execution facts, independent of document projections."""

import copy
from contextlib import nullcontext
from pathlib import PurePosixPath

from logbook_cli import records, unified
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.repository import artifact_refs, read_document, require_synced
from logbook_cli.task_identity import lookup, snapshot


def subject(value):
    if (
        not isinstance(value, dict)
        or set(value) != {"kind", "subject_id"}
        or value["kind"] not in {"human", "agent"}
    ):
        raise LbError("invalid subject kind/identity", EXIT_REFUSED)
    records.single_line(value["subject_id"], "subject_id")
    return value


def initial_runtime():
    return {
        "assignee": None,
        "assignment_revision": 0,
        "assignment_history": [],
        "current_binding_id": None,
        "execution_bindings": {},
        "result_sources": {},
    }


def assign_value(runtime, payload, unassign=False):
    if not isinstance(payload, dict) or set(payload) != (
        {"basis"} if unassign else {"subject", "basis"}
    ):
        raise LbError("assignment requires subject and basis", EXIT_REFUSED)
    records.single_line(payload["basis"], "basis")
    owner = None if unassign else subject(payload["subject"])
    if runtime.get("assignee") == owner:
        return
    runtime.setdefault("assignment_history", []).append(
        {
            "previous": runtime.get("assignee"),
            "subject": owner,
            "basis": payload["basis"],
        }
    )
    runtime["assignment_revision"] = runtime.get("assignment_revision", 0) + 1
    runtime["assignee"] = copy.deepcopy(owner)
    runtime["current_binding_id"] = None


def bind_value(runtime, payload):
    keys = {
        "id",
        "assignment_revision",
        "machine",
        "session_id",
        "adapter",
        "runtime_locator",
        "work_context",
        "input_ref",
        "basis",
        "observed_at",
    }
    if not isinstance(payload, dict) or set(payload) != keys:
        raise LbError("binding requires: " + ", ".join(sorted(keys)), EXIT_REFUSED)
    if not runtime.get("assignee") or payload["assignment_revision"] != runtime.get(
        "assignment_revision"
    ):
        raise LbError("binding requires current assignee and revision", EXIT_REFUSED)
    for key in keys - {"assignment_revision", "runtime_locator", "work_context"}:
        records.single_line(payload[key], key)
    records.observed(payload["observed_at"])
    context = payload["work_context"]
    if not isinstance(context, dict) or set(context) - {"cli_launcher"} != {
        "repository_ref",
        "working_directory",
    }:
        raise LbError("invalid work_context", EXIT_REFUSED)
    records.single_line(context["working_directory"], "working_directory")
    if "cli_launcher" in context:
        validate_cli_launcher(context["cli_launcher"])
    if context["repository_ref"] is not None:
        records.single_line(context["repository_ref"], "repository_ref")
    if payload["adapter"] == "orca":
        from logbook_cli.adapters import orca

        orca.validate_binding(payload)
    else:
        native_binding({**payload, "subject": runtime["assignee"]})
    value = copy.deepcopy(payload) | {"subject": copy.deepcopy(runtime["assignee"])}
    bindings = runtime.setdefault("execution_bindings", {})
    prior = bindings.get(payload["id"])
    if prior is not None:
        if prior != value:
            raise LbError("binding ID is immutable", EXIT_REFUSED)
        if runtime.get("current_binding_id") != payload["id"]:
            raise LbError("replacing a Task binding requires a new binding ID", EXIT_REFUSED)
        return
    bindings[payload["id"]] = value
    runtime["current_binding_id"] = payload["id"]


def require_unique_orca_session(tasks, task_id, binding):
    """Run under the shared Run writer before admitting an Orca binding."""
    for other_id, other in tasks.items():
        if other_id == task_id:
            continue
        current = other.get("execution_bindings", {}).get(other.get("current_binding_id"))
        if (
            current
            and current.get("adapter", "herdr") == "orca"
            and current["session_id"] == binding["session_id"]
            and current["runtime_locator"]["environment"]
            == binding["runtime_locator"]["environment"]
        ):
            raise LbError("Orca session already has a current Task binding", EXIT_REFUSED)


def native_binding(binding):
    from logbook_cli.adapters import herdr

    locator = binding["runtime_locator"]
    if binding.get("adapter", "herdr") != "herdr" or not isinstance(locator, dict):
        raise LbError("this operation requires a Herdr binding", EXIT_REFUSED)
    keys = {"workspace_id", "tab_id", "pane_id", "agent_id", "server"}
    if set(locator) != keys:
        raise LbError(
            "runtime_locator requires " + ", ".join(sorted(keys)), EXIT_REFUSED
        )
    item = {
        **locator,
        "machine": binding["machine"],
        "session_id": binding["session_id"],
    }
    herdr.validate_binding(
        {k: v for k, v in item.items() if k != "server"}
        | {"observed_at": binding["observed_at"], "basis": binding["basis"]}
    )
    records.single_line(item["server"], "server")
    return item


def validate_cli_launcher(path):
    records.single_line(path, "cli_launcher")
    if "\x00" in path or not PurePosixPath(path).is_absolute():
        raise LbError(
            "cli_launcher must be the verified absolute executable path", EXIT_REFUSED
        )


def launcher_versions(
    binding,
    expected_observation,
    *,
    working_directory=None,
    cli_launcher=None,
    ssh_target=None,
):
    import subprocess
    from importlib.metadata import PackageNotFoundError

    from logbook_cli.bootstrap import CliIdentity, cli_identity

    unknown = CliIdentity(None, None)
    try:
        sender = cli_identity()
    except (OSError, UnicodeError, PackageNotFoundError):
        sender = unknown
    try:
        recipient = recipient_launcher_version(
            binding, expected_observation, working_directory, cli_launcher, ssh_target
        )
    except (LbError, OSError, ValueError, subprocess.TimeoutExpired):
        recipient = unknown
    return sender, recipient


def recipient_launcher_version(
    binding, expected_observation, working_directory, cli_launcher, ssh_target
):
    """Read the exact bound launcher without entering input into the recipient pane."""
    from logbook_cli.bootstrap import CliIdentity

    unknown = CliIdentity(None, None)
    try:
        read = recipient_reader(
            binding, expected_observation, working_directory, cli_launcher, ssh_target
        )
    except LbError:
        return unknown

    return read_identity(read)


def read_identity(read):
    import json
    import re

    from logbook_cli.bootstrap import CliIdentity

    unknown = CliIdentity(None, None)

    def version_valid(version):
        return isinstance(version, str) and re.fullmatch(
            r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+.][a-zA-Z0-9.-]+)?", version
        )

    result = read("--build-identity")
    output = result.stdout.strip() if result.returncode == 0 else ""
    if output:
        try:
            identity = json.loads(output)
        except ValueError:
            identity = None
        if isinstance(identity, dict) and version_valid(identity.get("version")):
            implementation = identity.get("implementation")
            if isinstance(implementation, str) and re.fullmatch(
                r"[0-9a-f]{64}", implementation
            ):
                return CliIdentity(identity["version"], implementation)
    # Old launchers can report a version for diagnostics without proving compatibility.
    result = read("--version")
    version = result.stdout.strip() if result.returncode == 0 else ""
    return CliIdentity(version, None) if version_valid(version) else unknown


def recipient_reader(binding, expected_observation, working_directory, cli_launcher, ssh_target):

    from logbook_cli.adapters import herdr

    validate_cli_launcher(cli_launcher)
    remote = binding["machine"] != "local"
    if remote and (not isinstance(ssh_target, str) or not ssh_target.strip()):
        raise LbError("missing pinned execution endpoint", EXIT_REFUSED)
    current = herdr.inspect(binding)
    cwd = (current.get("observation") or {}).get("cwd")
    if (
        not current["live_verified"]
        or current["observation_token"] != expected_observation
        or not isinstance(cwd, str)
        or not PurePosixPath(cwd).is_absolute()
        or (working_directory is not None and cwd != working_directory)
    ):
        raise LbError("live session or execution cwd differs from the binding", EXIT_REFUSED)

    return launcher_reader(cli_launcher, cwd, remote, ssh_target)


def launcher_reader(cli_launcher, cwd, remote, ssh_target):
    import shlex
    import subprocess

    def read(*args):
        command = [cli_launcher, *args]
        if remote:
            command = [
                "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
                "--", ssh_target, f"cd {shlex.quote(cwd)} && exec {shlex.join(command)}",
            ]
        return subprocess.run(
            command, cwd=None if remote else cwd, capture_output=True, text=True, timeout=10,
        )

    return read


def result_value(runtime, refs, payload):
    if (
        not isinstance(payload, dict)
        or set(payload) - {"ref", "source", "version_ref", "observed_at"}
        or not {"ref", "source", "observed_at"} <= set(payload)
    ):
        raise LbError("invalid result source payload", EXIT_REFUSED)
    ref = payload["ref"]
    if ref not in refs:
        raise LbError("result ref is absent from current Task", EXIT_REFUSED)
    source = payload["source"]
    if not isinstance(source, dict):
        raise LbError("invalid source", EXIT_REFUSED)
    if set(source) in ({"binding_id"}, {"binding_id", "operation_id", "assignment_revision", "event_id"}):
        if source["binding_id"] not in runtime.get("execution_bindings", {}):
            raise LbError("source binding must belong to this Task", EXIT_REFUSED)
    else:
        if set(source) != {"kind", "subject_id", "basis"}:
            raise LbError(
                "source requires binding_id or subject and basis", EXIT_REFUSED
            )
        subject({k: source[k] for k in ("kind", "subject_id")})
        records.single_line(source["basis"], "basis")
    records.observed(payload["observed_at"])
    version = payload.get("version_ref")
    if version is not None:
        records.single_line(version, "version_ref")
    value = {
        "source": source,
        "version_ref": version,
        "observed_at": payload["observed_at"],
    }
    sources = runtime.setdefault("result_sources", {})
    prior = sources.get(ref)
    if prior and (prior["source"] != source or prior["version_ref"] != version):
        raise LbError(
            "conflicting result provenance; use a distinct versioned ref", EXIT_REFUSED
        )
    if prior is None:
        sources[ref] = copy.deepcopy(value)


def validate_operation_result(execution, runtime, task_id, source, events):
    from logbook_cli.adapters import herdr
    from logbook_cli.wait_state import native_position

    operation_id = source["operation_id"]
    binding_id = source["binding_id"]
    records.single_line(operation_id, "operation_id")
    records.single_line(binding_id, "binding_id")
    records.single_line(source["event_id"], "event_id")
    operation = execution["operations"].get(operation_id, {})
    request = operation.get("request", {})
    binding = runtime["execution_bindings"].get(binding_id)
    if (
        not binding or binding.get("adapter", "herdr") != "herdr"
        or runtime["current_binding_id"] != binding_id
        or type(source["assignment_revision"]) is not int
        or runtime["assignment_revision"] != source["assignment_revision"]
        or binding["assignment_revision"] != source["assignment_revision"]
        or operation.get("outcome") != "submitted" or request.get("task_id") != task_id
        or request.get("binding_id") != binding_id
        or request.get("binding_digest") != unified.digest(binding)
        or not any(
            fact["kind"] == "business-action" and fact.get("operation_id") == operation_id
            and fact["outcome"] == "started" for fact in execution["facts"]
        )
    ):
        raise LbError("result requires the submitted operation and current started assignment", EXIT_REFUSED)
    matches = [event["observation"] for event in events if event["id"] == source["event_id"]]
    native = native_binding(binding)
    if len(matches) != 1:
        raise LbError("result requires a unique managed Herdr completion event", EXIT_REFUSED)
    observed = matches[0]
    completion = observed.get("native_completion")
    observed_binding = observed.get("binding", {})
    if (
        observed.get("kind") != "settled"
        or observed.get("operation_id") not in (None, operation_id)
        or not isinstance(completion, dict) or native_position(completion) != completion
        or any(observed_binding.get(key) != value for key, value in native.items())
    ):
        raise LbError("result completion event does not match the authorized native turn", EXIT_REFUSED)
    if observed.get("operation_id") is None:
        baseline = herdr.prompt_baseline(native, operation.get("receipt"))
        if (
            baseline is None or completion["terminal_id"] != baseline["terminal_id"]
            or not 1 <= completion["state_change_seq"] - baseline["state_change_seq"] <= 2
        ):
            raise LbError("early Herdr completion does not match the submitted receipt baseline", EXIT_REFUSED)
    return binding, operation


def operation_result_digest(doc, ref):
    from hashlib import sha256

    from logbook_cli import state
    from logbook_cli.document import safe_path

    path = safe_path(doc.root, ref, field="operation result file")
    data = state.read_regular(doc.root, path, limit=16 * 1024 * 1024)
    if len(data) > 16 * 1024 * 1024:
        raise LbError("operation result file exceeds the verification limit", EXIT_REFUSED)
    return sha256(data).hexdigest()


def verify_operation_reply(doc, binding, operation, ref):
    from datetime import datetime
    from pathlib import Path

    from logbook_cli.adapters import codex_replies

    digest = operation_result_digest(doc, ref)
    try:
        if binding["machine"] != "local":
            raise ValueError
        initiated = datetime.fromisoformat(operation["binding_evidence"]["verified_at"])
        if initiated.utcoffset() is None:
            raise ValueError
        prompt_digest = operation["request"]["message_digest"]
        native_turn = None
        if operation["request"].get("delivery") == "herdr_claim":
            from logbook_cli.services.herdr_pickup import WAKE_DIGEST

            prompt_digest = operation["herdr_pickup"].get("wake_sha256", WAKE_DIGEST)
            native_turn = operation["herdr_pickup"]["started"]["turn_id"]
        proof = codex_replies.read_task_result(
            binding["session_id"], Path(binding["work_context"]["working_directory"]),
            operation["id"], prompt_digest, initiated, digest, expected_turn=native_turn,
        )
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise LbError("native operation result proof unavailable", EXIT_REFUSED) from exc
    if not isinstance(proof, codex_replies.Reply):
        raise LbError("no completed native reply for the exact operation prompt and result bytes", EXIT_REFUSED)
    evidence = {"result_sha256": digest, "reply_sha256": proof.digest, "observed_at": proof.observed_at}
    if native_turn is not None:
        evidence["turn_id"] = native_turn
    return evidence


def mutate(root, log, task_id, input_file, execution_token, dry_run, action):
    doc = read_document(root, log)
    from logbook_cli.services.agent_observation import _input

    payload = _input(doc, input_file)
    orca_bind = action == "bind" and isinstance(payload, dict) and payload.get("adapter") == "orca"
    if orca_bind:
        from logbook_cli.adapters import orca
        from logbook_cli.services.run_ownership import require_coordinator

        _, snapshot = unified.locate(doc.root, doc.path, required=True)
        if execution_token != unified.section_token(snapshot, "execution"):
            raise LbError("execution version conflict; reread context", EXIT_REFUSED)
        require_coordinator(snapshot)
        candidate = copy.deepcopy(snapshot["execution"]["tasks"].get(task_id, initial_runtime()))
        bind_value(candidate, payload)
        orca.inspect(payload, orca.configured_executable(doc.root))
    native_evidence = None
    if (
        action == "result-source" and isinstance(payload, dict)
        and isinstance(payload.get("source"), dict) and "operation_id" in payload["source"]
    ):
        from logbook_cli import observation
        from logbook_cli.services.run_ownership import require_coordinator

        _, snapshot = unified.locate(doc.root, doc.path, required=True)
        if execution_token != unified.section_token(snapshot, "execution"):
            raise LbError("execution version conflict; reread context", EXIT_REFUSED)
        require_coordinator(snapshot)
        current, task = require_synced(root, log, task_id)
        execution = snapshot["execution"]
        runtime = copy.deepcopy(execution["tasks"].get(task_id, initial_runtime()))
        result_value(runtime, artifact_refs(task), payload)
        monitoring, _ = observation.read(current)
        binding, operation = validate_operation_result(
            execution, runtime, task_id, payload["source"], (monitoring or {}).get("events", []),
        )
        native_evidence = verify_operation_reply(current, binding, operation, payload["ref"])
    writer = unified.retry_writer if orca_bind else unified.writer
    with writer(doc.root, doc.path, dry_run):
        doc, task = require_synced(root, log, task_id)
        path, value = unified.locate(doc.root, doc.path, required=True)
        if execution_token != unified.section_token(value, "execution"):
            raise LbError("execution version conflict; reread context", EXIT_REFUSED)
        if action in {"assign", "unassign", "bind"}:
            from logbook_cli.services.run_ownership import require_coordinator

            require_coordinator(value)
        runtime = copy.deepcopy(
            value["execution"]["tasks"].get(task_id, initial_runtime())
        )
        if (
            task.human
            and action in {"assign", "bind"}
            and (action == "bind" or payload.get("subject", {}).get("kind") != "human")
        ):
            raise LbError("human Task cannot be delegated to an Agent", EXIT_REFUSED)
        reservation = nullcontext()
        if action == "assign":
            assign_value(runtime, payload)
        elif action == "unassign":
            assign_value(runtime, payload, True)
        elif action == "bind":
            bind_value(runtime, payload)
            if orca_bind:
                from logbook_cli.services import orca_ownership

                require_unique_orca_session(value["execution"]["tasks"], task_id, payload)
                reservation = orca_ownership.reserve(
                    doc, value, task_id, payload, dry_run=dry_run
                )
        elif action == "result-source":
            result_value(runtime, artifact_refs(task), payload)
            source = payload["source"]
            if "operation_id" in source:
                from logbook_cli import observation
                from logbook_cli.services.run_ownership import require_coordinator

                require_coordinator(value)
                monitoring, _ = observation.read(doc)
                validate_operation_result(
                    value["execution"], runtime, task_id, source,
                    (monitoring or {}).get("events", []),
                )
                if native_evidence is None or operation_result_digest(doc, payload["ref"]) != native_evidence["result_sha256"]:
                    raise LbError("operation result bytes changed before registration", EXIT_REFUSED)
                provenance = runtime["result_sources"][payload["ref"]]
                if provenance.get("native_evidence", native_evidence) != native_evidence:
                    raise LbError("operation result native evidence changed", EXIT_REFUSED)
                provenance["native_evidence"] = native_evidence
        prior = value["execution"]["tasks"].get(task_id)
        if (
            action in {"assign", "unassign", "bind"}
            and prior
            and (
                prior.get("assignee") != runtime.get("assignee")
                or prior.get("current_binding_id") != runtime.get("current_binding_id")
            )
        ):
            from logbook_cli.services.readiness import require_binding_settled

            require_binding_settled(value["execution"], task_id)
        changed = prior != runtime
        value["execution"]["tasks"][task_id] = runtime
        with reservation:
            if changed and not dry_run:
                unified.publish_run(doc.root, path, value)
        return {
            "changed": changed,
            "task_id": task_id,
            "runtime": runtime,
            "dry_run": dry_run,
            "version_token": execution_token
            if dry_run
            else unified.section_token(value, "execution"),
        }


def show(root, log, task_id):
    doc = read_document(root, log)
    _, value = unified.locate(doc.root, doc.path, required=True)
    return show_snapshot(doc, value, task_id)


def show_snapshot(doc, value, task_id):
    runtime = value["execution"]["tasks"].get(task_id, initial_runtime())
    try:
        task, _, item = lookup(doc, task_id)
    except LbError:
        from logbook_cli.task_identity import bindings

        if task_id in bindings(doc) or task_id not in value["execution"]["tasks"]:
            raise
        return {
            "task_id": task_id,
            "detached": True,
            "runtime": runtime,
            "sync_status": doc.sync_status,
        }
    return {
        "task": snapshot(task, item, doc),
        "runtime": runtime,
        "sync_status": doc.sync_status,
        "results": [
            {
                "ref": ref,
                "source_status": "known"
                if ref in runtime["result_sources"]
                else "unknown",
                "provenance": runtime["result_sources"].get(ref),
            }
            for ref in artifact_refs(task)
        ],
    }


def inspect(root, log, task_id, binding_id):
    from logbook_cli.adapters import herdr

    view = show(root, log, task_id)
    binding = view["runtime"]["execution_bindings"].get(binding_id)
    if binding is None:
        raise LbError("binding not found", EXIT_REFUSED)
    if binding.get("adapter", "herdr") == "orca":
        from logbook_cli.adapters import orca

        observation = orca.inspect(binding, orca.configured_executable(root))
        return {
            "binding": binding, "observation": observation,
            "observation_token": unified.digest(observation), "sync_status": view["sync_status"],
        }
    else:
        native, _ = herdr.resolve_binding_scope(native_binding(binding))
        observation = herdr.inspect(native)
    return {
        "binding": binding,
        "observation": observation,
        "sync_status": view["sync_status"],
    }


def probe_session(native, *, directory=None):
    """Inspect metadata for a caller-admitted binding, never pane contents."""
    from logbook_cli.adapters import herdr
    from logbook_cli.wait_state import normalized

    try:
        pinned, _ = herdr.resolve_binding_scope(native)
        machine, pane = pinned["machine"], pinned["pane_id"]
        options = herdr.binding_server(pinned)
        window = herdr.invoke(machine, "pane", "get", pane, **options)["result"]["pane"]
        agent = herdr.invoke(machine, "agent", "get", pane, **options)["result"]["agent"]
        observed = herdr.binding_observation(pinned, window, agent)
        if observed["binding"] != pinned:
            return "identity_changed"
        if directory is not None and agent.get("foreground_cwd", window.get("foreground_cwd")) != directory:
            return "identity_changed"
        return normalized(observed["state"])
    except (LbError, OSError, KeyError, TypeError, AttributeError, ValueError):
        return "unknown"


def listener_status(doc):
    from logbook_cli import observation

    try:
        with observation.listener_lock(doc, create=False):
            return "free"
    except LbError as exc:
        if exc.message == "listener_busy: observation already has a listener":
            return "held"
    except OSError:
        pass
    return "unknown"


def dispatch_launcher(binding, *, live):
    """Use only admitted metadata and the pinned CLI, never read pane content."""
    import os
    import subprocess
    import sys

    from logbook_cli.adapters import herdr
    from logbook_cli.bootstrap import cli_identity
    from logbook_cli.services import managed_host

    context = (binding or {}).get("work_context", {})
    launcher = context.get("cli_launcher")
    directory = context.get("working_directory")
    sender = cli_identity()
    local = binding and binding["machine"] == "local"
    result = dict(sender=sender._asdict(), recipient=None, match=None,
                  launcher=launcher, directory=directory, session="unknown",
                  seatbelt_available=bool(sys.platform == "darwin" and os.access(managed_host.SEATBELT, os.X_OK)) if local else None,
                  host_identity="unverified", neutral_turn="unverified", protected=None)
    if not live or not binding:
        return result
    try:
        pinned, target = herdr.resolve_binding_scope(native_binding(binding))
        result["session"] = probe_session(pinned, directory=directory)
        if result["session"] != "idle" or not directory or not PurePosixPath(directory).is_absolute():
            return result
        validate_cli_launcher(launcher)
        if not local and not target:
            return result
        recipient = read_identity(launcher_reader(launcher, directory, not local, target))
        result["recipient"] = recipient._asdict()
        if recipient.implementation and sender.implementation:
            result["match"] = recipient == sender
    except (LbError, OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
        pass
    return result
