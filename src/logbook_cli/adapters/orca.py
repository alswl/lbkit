"""Resolve local Orca identities using the official CLI's structured metadata."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath

from logbook_cli import configuration, records
from logbook_cli.document import EXIT_REFUSED, LbError

SESSION_PREFIX = "orca_session_id:"
LOCATOR_FIELDS = {
    "environment", "runtime_id", "worktree_id", "worktree_instance_id", "recipient"
}


def identity(value):
    if isinstance(value, str) and value:
        return value if value.startswith(SESSION_PREFIX) else SESSION_PREFIX + value
    return None


def validate_binding(binding):
    locator = binding["runtime_locator"]
    if not isinstance(locator, dict) or set(locator) != LOCATOR_FIELDS:
        raise LbError("invalid Orca runtime_locator", EXIT_REFUSED)
    for field in LOCATOR_FIELDS - {"recipient"}:
        records.single_line(locator[field], field)
    if binding["machine"] != "local" or locator["environment"] != "local":
        raise LbError("Orca binding requires the local environment", EXIT_REFUSED)
    session = binding["session_id"]
    if not session.startswith(SESSION_PREFIX) or session == SESSION_PREFIX:
        raise LbError("Orca binding requires a native session ID", EXIT_REFUSED)
    directory = binding["work_context"]["working_directory"]
    if not PurePosixPath(directory).is_absolute():
        raise LbError("Orca binding requires an absolute work directory", EXIT_REFUSED)
    recipient = locator["recipient"]
    if not isinstance(recipient, dict) or set(recipient) != {"kind", "address"}:
        raise LbError("invalid Orca recipient", EXIT_REFUSED)
    address = recipient["address"]
    records.single_line(address, "recipient address")
    if recipient["kind"] == "terminal" and address.startswith("term_") and address != "term_":
        return
    if recipient["kind"] == "chat" and address == session:
        return
    raise LbError("Orca recipient does not match its address kind", EXIT_REFUSED)


def configured_executable(root=None):
    config_path = Path(root).resolve() / configuration.NAME if root is not None else None
    configured = None
    if config_path is not None and (config_path.exists() or config_path.is_symlink()):
        _, _, value = configuration.read(config_path.parent)
        configured = configuration.runtime_settings(value["settings"]).get("orca", {}).get("cli_command")
    executable = os.environ.get("ORCA_CLI_COMMAND")
    if executable is not None:
        return configuration.orca_cli_path(executable, "ORCA_CLI_COMMAND")
    return configured if configured is not None else "orca"


class CommandNotStarted(LbError):
    """The pinned local CLI could not be executed."""


def request(executable, *arguments):
    try:
        response = subprocess.run(
            [executable, *arguments, "--environment", "local", "--json"],
            capture_output=True, text=True, check=True, timeout=10,
        )
        envelope = json.loads(response.stdout)
        runtime_id = envelope["_meta"]["runtimeId"]
        result = envelope["result"]
        if (
            envelope["ok"] is True
            and isinstance(runtime_id, str)
            and runtime_id
            and isinstance(result, dict)
        ):
            return runtime_id, result
    except (FileNotFoundError, PermissionError) as exc:
        raise CommandNotStarted("Orca CLI could not be executed", EXIT_REFUSED) from exc
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        pass
    raise LbError("Orca CLI metadata unavailable", EXIT_REFUSED)


def rows(result, collection):
    items = result.get(collection)
    if not isinstance(items, list) or any(not isinstance(row, dict) for row in items):
        raise LbError(f"Orca {collection} metadata unavailable", EXIT_REFUSED)
    return items


def inventory(executable, object_name, collection):
    runtime_id, result = request(executable, object_name, "list")
    if result.get("truncated") is not False:
        raise LbError(f"Orca {object_name} inventory incomplete", EXIT_REFUSED)
    return runtime_id, rows(result, collection)


def unique(rows, field, description):
    matches = [row for row in rows if field(row)]
    if len(matches) != 1:
        raise LbError(f"Orca {description} missing or ambiguous", EXIT_REFUSED)
    return matches[0]


def locate(executable, session, worktree_id, directory):
    """Resolve an explicitly selected native session on one worktree instance."""
    if identity(session) != session or session == SESSION_PREFIX:
        raise LbError("Orca lookup requires a native session ID", EXIT_REFUSED)
    runtime_id, worktrees = inventory(executable, "worktree", "worktrees")
    worktree = unique(worktrees, lambda row: row.get("id") == worktree_id, "worktree")
    instance = worktree.get("instanceId")
    if not isinstance(instance, str) or not instance or worktree.get("path") != directory:
        raise LbError("Orca worktree identity or directory mismatch", EXIT_REFUSED)

    agent_runtime, shown = request(executable, "agent", "show", session)
    places = rows(shown, "places")
    if len(places) != 1 or identity(shown.get("orcaSessionId")) != session:
        raise LbError("Orca session placement missing or ambiguous", EXIT_REFUSED)
    agent = places[0]
    if (
        agent_runtime != runtime_id
        or identity(agent.get("orcaSessionId")) != session
        or shown.get("kind") != agent.get("kind")
        or agent.get("worktreeId") != worktree_id
        or agent.get("hostId") != worktree.get("hostId")
        or not worktree.get("hostId")
    ):
        raise LbError("Orca session scope mismatch", EXIT_REFUSED)
    kind = agent.get("kind")
    if kind == "chat":
        address = session
    elif kind == "terminal":
        terminal_runtime, terminals = inventory(executable, "terminal", "terminals")
        terminal = unique(
            terminals,
            lambda row: row.get("worktreeId") == worktree_id
            and isinstance(row.get("tabId"), str) and bool(row["tabId"])
            and isinstance(row.get("leafId"), str) and bool(row["leafId"])
            and agent.get("paneKey") == f'{row["tabId"]}:{row["leafId"]}',
            "terminal placement",
        )
        if (
            terminal_runtime != runtime_id
            or terminal.get("worktreePath") != directory
            or terminal.get("executionHostId") != worktree.get("hostId")
            or terminal.get("verdict") != "live"
            or terminal.get("connected") is not True
            or terminal.get("writable") is not True
            or terminal.get("orphaned") is not False
        ):
            raise LbError("Orca terminal is outside the verified live scope", EXIT_REFUSED)
        address = terminal.get("handle")
    else:
        raise LbError("unknown Orca session kind", EXIT_REFUSED)

    binding = {
        "adapter": "orca",
        "machine": "local",
        "session_id": session,
        "runtime_locator": {
            "environment": "local",
            "runtime_id": runtime_id,
            "worktree_id": worktree_id,
            "worktree_instance_id": instance,
            "recipient": {"kind": kind, "address": address},
        },
        "work_context": {"repository_ref": None, "working_directory": directory},
    }
    validate_binding(binding)
    return binding


def inspect(binding, executable=None):
    validate_binding(binding)
    current = locate(
        executable if executable is not None else configured_executable(),
        binding["session_id"], binding["runtime_locator"]["worktree_id"],
        binding["work_context"]["working_directory"],
    )
    if current["runtime_locator"] != binding["runtime_locator"]:
        raise LbError("Orca runtime binding differs from the live target", EXIT_REFUSED)
    return current


def worktree_selector(executable, binding):
    """Resolve an exact workspace selector and recheck the returned instance."""
    locator = binding["runtime_locator"]
    for prefix in ("id:", "folder:"):
        selector = prefix + locator["worktree_id"]
        try:
            runtime, result = request(executable, "worktree", "show", "--worktree", selector)
        except LbError:
            continue
        row = result.get("worktree")
        if (
            runtime == locator["runtime_id"]
            and isinstance(row, dict)
            and row.get("id") == locator["worktree_id"]
            and row.get("instanceId") == locator["worktree_instance_id"]
            and row.get("path") == binding["work_context"]["working_directory"]
        ):
            return selector
    raise LbError("Orca worktree has no verified exact CLI selector", EXIT_REFUSED)


def notification_selector(executable, binding):
    original = worktree_selector(executable, binding)
    runtime, result = request(executable, "worktree", "show", "--worktree", original)
    row = result.get("worktree", {})
    identity_key = (row.get("identity") or {}).get("key")
    if runtime != binding["runtime_locator"]["runtime_id"] or not isinstance(identity_key, str) or not identity_key:
        raise LbError("Orca worktree has no official identity selector", EXIT_REFUSED)
    selector = "identity:" + identity_key
    verify_selector(executable, binding, selector)
    return selector


def verify_selector(executable, binding, selector):
    runtime, result = request(executable, "worktree", "show", "--worktree", selector)
    row = result.get("worktree", {})
    locator = binding["runtime_locator"]
    if (
        runtime != locator["runtime_id"]
        or row.get("id") != locator["worktree_id"]
        or row.get("instanceId") != locator["worktree_instance_id"]
        or row.get("path") != binding["work_context"]["working_directory"]
    ):
        raise LbError("Orca notification workspace instance changed", EXIT_REFUSED)


def sender_preflight(executable, binding, selector, origin_path, *, event_driven=False):
    """Verify from the actual sender shell, immediately before inert mail."""
    from logbook_cli.services.captain_handoff import trusted_file

    if event_driven:
        from logbook_cli.adapters.monitoring_wake import wait_sender_origin

        origin = wait_sender_origin(Path(origin_path))
    else:
        deadline = time.monotonic() + 5
        while True:
            try:
                origin = json.loads(trusted_file(Path(origin_path)))
                break
            except FileNotFoundError:
                if time.monotonic() >= deadline:
                    raise LbError("Orca sender creation was not recorded", EXIT_REFUSED)
                time.sleep(0.05)
    handle = os.environ.get("ORCA_TERMINAL_HANDLE")
    expected_runtime = binding["runtime_locator"]["runtime_id"]
    if not handle or handle != origin.get("sender_handle") or origin.get("runtime_id") != expected_runtime:
        raise LbError("Orca sender is outside its original launch", EXIT_REFUSED)
    runtime, result = request(executable, "terminal", "show", "--terminal", handle)
    terminal = result.get("terminal", {})
    actual = terminal_identity(terminal, binding)
    if (
        runtime != expected_runtime or terminal.get("handle") != handle
        or actual is None or terminal.get("connected") is not True
        or (origin.get("terminal_identity") is not None and origin["terminal_identity"] != actual)
    ):
        raise LbError("Orca sender terminal placement changed", EXIT_REFUSED)
    verify_selector(executable, binding, selector)
    inspect(binding, executable)
    if event_driven:
        scope, inventory_result = request(
            executable, "terminal", "list", "--worktree", selector, "--limit", "2"
        )
        terminals = rows(inventory_result, "terminals")
        if (
            scope != expected_runtime
            or inventory_result.get("truncated") is not False
            or len(terminals) != 1
            or terminals[0].get("handle") != handle
            or terminal_identity(terminals[0], binding) != actual
            or transcript(binding, executable)["state"] != "done"
        ):
            raise LbError(
                "Orca notification chat or sender isolation is unverified", EXIT_REFUSED
            )


def notification_command(executable, address, notice, output, sender, *, resume=False, guard=None, monitoring_body=None):
    """Construct shell startup code with no work content or caller override."""
    import shlex

    if monitoring_body is not None:
        body = monitoring_body
    elif resume == "bridge":
        body = (
            "Continue the prepared lb Herdr bridge challenge in this conversation. "
            "Use the original socket and challenge to authorize, then inspect and send "
            "the fixed operation. Do not prepare another challenge."
        )
    elif resume:
        body = (
            "Continue the prepared lb operation in this conversation. Use the existing "
            "challenge and original notice metadata; do not prepare or start another task."
        )
    else:
        body = (
            f"lb-orca-notice {notice}\n"
            "In the assigned Logbook, run lb agent orca claim-context with this notice "
            "and the Orca message ID. Use only the Logbook already assigned to your seat."
        )
    argv = [
        executable, "orchestration", "send", "--environment", "local", "--type",
        "question" if monitoring_body is not None else "dispatch", "--to", address, "--subject",
        "lb monitoring event" if monitoring_body is not None else
        "lb continue prepared operation" if resume else "lb task available",
        "--body", body, "--json", "--full",
    ]
    pending = shlex.quote(str(output) + ".pending")
    checked = ""
    if guard is not None:
        binding, selector, origin = guard
        source = Path(__file__).resolve().parents[2]
        entry = (
            "import json,sys; sys.path.insert(0,sys.argv[1]); "
            "from logbook_cli.adapters.orca import sender_preflight; "
            "sender_preflight(sys.argv[2],json.loads(sys.argv[3]),sys.argv[4],sys.argv[5],"
            f"event_driven={monitoring_body is not None})"
        )
        refused = shlex.quote(str(output) + ".refused")
        on_refusal = (
            f"{{ printf '%s\\n' preflight_refused > {refused}; exit 1; }}; "
            if monitoring_body is not None else "exit 1; "
        )
        checked = shlex.join([
            sys.executable, "-I", "-B", "-c", entry, str(source), executable,
            json.dumps(binding, separators=(",", ":")), selector, str(origin),
        ]) + " || " + on_refusal
    shell = (
        'test -n "$ORCA_TERMINAL_HANDLE" || exit 1; '
        f'printf "%s" "$ORCA_TERMINAL_HANDLE" > {shlex.quote(str(sender))} || exit 1; '
        f'{checked}{shlex.join(argv)} > {pending}; status=$?; '
        f'/bin/mv -f {pending} {shlex.quote(str(output))} || exit 1; '
        'exit "$status"'
    )
    return "exec " + shlex.join(["/bin/sh", "-c", shell])


def sender_title(notice):
    return "lb-monitoring-" + notice


class SenderNotStarted(LbError):
    """The local terminal-create CLI never started."""


def notification(executable, binding, notice, directory, record_sender, *, resume=False, monitoring_body=None, before_create=None):
    """Use a dedicated Orca shell and retain its original send receipt."""
    selector = notification_selector(executable, binding)
    output, sender = directory / "receipt", directory / "sender"
    target = {
        key: binding[key] for key in ("adapter", "machine", "session_id", "runtime_locator")
    }
    target["work_context"] = {"working_directory": binding["work_context"]["working_directory"]}
    if before_create is not None:
        before_create()
    title = ("--title", sender_title(notice)) if monitoring_body is not None else ()
    try:
        runtime, result = request(
            executable, "terminal", "create", "--worktree", selector, *title, "--command",
            notification_command(
                executable, binding["runtime_locator"]["recipient"]["address"],
                notice, output, sender, resume=resume, guard=(target, selector, directory / "origin"),
                monitoring_body=monitoring_body,
            ),
        )
    except CommandNotStarted as exc:
        raise SenderNotStarted("Orca sender create was not invoked", EXIT_REFUSED) from exc
    terminal = result.get("terminal")
    handle = terminal.get("handle") if isinstance(terminal, dict) else None
    if (
        runtime != binding["runtime_locator"]["runtime_id"]
        or not isinstance(handle, str)
        or not handle.startswith("term_")
    ):
        raise LbError("Orca sender shell creation receipt could not be verified", EXIT_REFUSED)
    origin = {"sender_handle": handle, "runtime_id": runtime}
    creation = terminal_identity(terminal, binding)
    if creation is not None:
        origin["terminal_identity"] = creation
    record_sender(origin)
    try:
        request(executable, "terminal", "wait", "--terminal", handle,
                "--for", "exit", "--timeout-ms", "8000")
    except LbError:
        # The ephemeral shell may have exited before wait was registered.
        pass
    origin["cleanup"] = sender_cleanup(executable, binding, origin)
    record_sender(origin)


def terminal_identity(terminal, binding):
    keys = ("tabId", "leafId", "incarnationId", "ptyId")
    if (
        terminal.get("worktreeId") == binding["runtime_locator"]["worktree_id"]
        and terminal.get("worktreePath") == binding["work_context"]["working_directory"]
        and all(isinstance(terminal.get(key), str) and terminal[key] for key in keys)
    ):
        return {key: terminal[key] for key in keys}
    return None


def locate_sender(executable, binding, origin):
    """Recover a lost create receipt only from a uniquely identified native shell."""
    if not origin.get("launch_title"):
        return None
    selector = notification_selector(executable, binding)
    runtime, result = request(executable, "terminal", "list", "--worktree", selector)
    if runtime != origin.get("runtime_id") or result.get("truncated") is not False:
        return None
    found = [row for row in rows(result, "terminals") if row.get("title") == origin["launch_title"]]
    if len(found) != 1:
        return None
    identity = terminal_identity(found[0], binding)
    handle = found[0].get("handle")
    if not identity or not isinstance(handle, str) or not handle.startswith("term_"):
        return None
    return {"terminal_identity": identity, "sender_handle": handle}


def sender_cleanup(executable, binding, origin):
    try:
        runtime, terminals = inventory(executable, "terminal", "terminals")
    except LbError:
        return "unverified"
    if runtime != origin["runtime_id"]:
        return "unverified"
    matches = [row for row in terminals if row.get("handle") == origin["sender_handle"]]
    if not matches:
        return "absent"
    if len(matches) != 1 or not origin.get("terminal_identity"):
        return "unverified"
    if terminal_identity(matches[0], binding) != origin["terminal_identity"]:
        return "identity_changed"
    return "retained"


def notification_receipt(notice, directory, origin):
    from logbook_cli.services.captain_handoff import trusted_file

    try:
        handle = origin["sender_handle"]
        if trusted_file(directory / "sender").decode() != handle:
            raise ValueError
        envelope = json.loads(trusted_file(directory / "receipt"))
        message = envelope["result"].get("message", envelope["result"])
        message_id = message.get("messageId", message.get("id"))
        if (
            envelope["ok"] is not True
            or envelope["_meta"]["runtimeId"] != origin["runtime_id"]
            or not isinstance(message_id, str)
            or not message_id.strip()
        ):
            raise ValueError
    except (OSError, AttributeError, KeyError, TypeError, ValueError) as exc:
        raise LbError("Orca notification outcome unknown; do not resend", EXIT_REFUSED) from exc
    return {
        "message_id": message_id, "sender_handle": handle, "notice": notice,
        "sender_cleanup": origin.get("cleanup", "unverified"),
    }


def launch_arguments(mapping, selector, retry_launch=None, *, prompt=None):
    args = [
        "agent", "launch", "--agent", mapping["agent_id"], "--worktree", selector,
        "--model", mapping["model"], "--effort", mapping["effort"],
        "--surface", mapping["surface"],
    ]
    if prompt is not None:
        args.extend(("--prompt", prompt))
    if retry_launch is not None:
        args.extend(("--retry-launch", retry_launch))
    return args


def launch(
    executable, mapping, selector, directory, runtime_id, retry_launch=None,
    *, worktree_id=None, prompt=None,
):
    """Return only durable launch evidence or a runtime-supplied recovery ID."""
    try:
        process = subprocess.run(
            [executable, *launch_arguments(mapping, selector, retry_launch, prompt=prompt),
             "--environment", "local", "--json"],
            cwd=directory, capture_output=True, text=True, timeout=30,
        )
        envelope = json.loads(process.stdout)
        if envelope.get("_meta", {}).get("runtimeId") not in {None, runtime_id}:
            return {"status": "unknown"}
        if process.returncode or envelope.get("ok") is not True:
            error = envelope.get("error") or {}
            detail = error.get("details") or {}
            recovery = error.get("operationId") or detail.get("operationId")
            if isinstance(recovery, str) and recovery and not recovery.startswith("-"):
                return {"status": "unknown", "native_operation_id": recovery}
            return {"status": "unknown"}
        if envelope["_meta"]["runtimeId"] != runtime_id:
            return {"status": "unknown"}
        result = envelope["result"]
        receipt = result.get("launch", result)
        if worktree_id is not None and receipt.get("worktreeId") != worktree_id:
            return {"status": "unknown"}
        outcome = receipt["outcome"]
        kind, handle = outcome["kind"], outcome["handle"]
        if kind not in {"terminal", "chat"} or not isinstance(handle, str) or not handle:
            return {"status": "unknown"}
        if not handle.startswith("term_" if kind == "terminal" else SESSION_PREFIX):
            return {"status": "unknown"}
        evidence = {"status": "launched", "kind": kind, "address": handle}
        native_id = receipt.get("operationId") or result.get("operationId")
        if isinstance(native_id, str) and native_id:
            evidence["native_operation_id"] = native_id
        if kind != mapping["surface"]:
            evidence["status"] = "surface_mismatch"
        if prompt is not None:
            outcome = (receipt.get("prompt") or {}).get("outcome")
            if isinstance(outcome, str):
                evidence["bootstrap_outcome"] = outcome
            if outcome not in ("journaled", "handed-to-terminal") and evidence["status"] == "launched":
                evidence["status"] = "bootstrap_unverified"
        return evidence
    except (OSError, subprocess.SubprocessError, AttributeError, KeyError, TypeError, ValueError):
        return {"status": "unknown"}


def transcript(binding, executable):
    """Read the official newest-entry window for an explicitly addressed conversation."""
    runtime_id, result = request(executable, "agent", "read", binding["session_id"], "--limit", "100")
    if runtime_id != binding["runtime_locator"]["runtime_id"]:
        raise LbError("Orca transcript runtime changed", EXIT_REFUSED)
    return transcript_snapshot(result, binding["session_id"])


def transcript_snapshot(result, session_id):
    if (
        identity(result.get("orcaSessionId")) != session_id
        or type(result.get("limited")) is not bool
    ):
        raise LbError("Orca transcript window is invalid or from another session", EXIT_REFUSED)
    entries = rows(result, "entries")
    if len(entries) > 100 or any(not transcript_entry(entry) for entry in entries):
        raise LbError("Orca transcript entries cannot be authenticated", EXIT_REFUSED)
    if result["limited"] and not entries:
        raise LbError("Orca transcript window is empty and limited", EXIT_REFUSED)
    return {
        "session_id": session_id, "state": result.get("state"), "entries": entries,
        "limited": result["limited"], "source": result.get("source"),
    }


def transcript_entry(entry):
    if entry.get("kind") == "tool" and "role" not in entry:
        return (
            isinstance(entry.get("name"), str)
            and isinstance(entry.get("state"), str)
            and "text" not in entry
        )
    return (
        isinstance(entry.get("kind"), str)
        and isinstance(entry.get("role"), str)
        and isinstance(entry.get("text"), str)
        and ("tools" not in entry or isinstance(entry["tools"], list))
    )


def native_agent(binding, executable):
    return native_place(binding, executable)["agent"]


def native_place(binding, executable):
    session = binding["session_id"]
    locator = binding["runtime_locator"]
    runtime, shown = request(executable, "agent", "show", session)
    places = rows(shown, "places")
    if (
        runtime != locator["runtime_id"]
        or identity(shown.get("orcaSessionId")) != session
        or len(places) != 1
        or identity(places[0].get("orcaSessionId")) != session
        or places[0].get("worktreeId") != locator["worktree_id"]
        or places[0].get("kind") != locator["recipient"]["kind"]
        or not isinstance(places[0].get("agent"), str)
        or not places[0]["agent"].strip()
    ):
        raise LbError("Orca native agent is unavailable for process selection", EXIT_REFUSED)
    return places[0]
