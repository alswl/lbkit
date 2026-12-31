"""Herdr reads and one-shot controls, using full handles and explicit observations."""

import hashlib
import json
import os
import re
import shutil
import subprocess

from logbook_cli import records
from logbook_cli.document import EXIT_REFUSED, EXIT_USAGE, LbError


def available():
    return {
        "adapter": "herdr",
        "installed": shutil.which("herdr") is not None,
        "caller_managed": os.environ.get("HERDR_ENV") == "1",
        "session_identity": "inspect the selected recipient; not inferred from pane identity",
    }


def scope_command(machine):
    """Read Local status or configured machine profiles for scope admission."""
    return (
        ("status", "--json")
        if machine == "local"
        else ("machine", "list", "--json")
    )


def machine_profile(machine, value):
    if not isinstance(value, list) or any(
        not isinstance(profile, dict) for profile in value
    ):
        raise LbError("machine profiles unavailable", EXIT_REFUSED)
    matches = [profile for profile in value if profile.get("id") == machine]
    if not matches:
        matches = [profile for profile in value if profile.get("label") == machine]
    if len(matches) != 1:
        raise LbError(
            "missing or ambiguous machine profile; no fallback allowed", EXIT_REFUSED
        )
    return matches[0]


def scope_machine(machine, server, value):
    """Validate a binding's server and pin remote selectors to a stable ID."""
    if machine == "local":
        scope = value.get("server", {}) if isinstance(value, dict) else {}
        if (
            not isinstance(scope, dict)
            or not scope.get("running")
            or scope.get("compatible") is False
            or (scope.get("session") or "default") != server
        ):
            raise LbError("server scope mismatch; no fallback allowed", EXIT_REFUSED)
        return machine
    profile = machine_profile(machine, value)
    identity = profile.get("id")
    if (
        profile.get("enabled") is not True
        or profile.get("session") != server
        or not isinstance(identity, str)
        or not identity.strip()
        or identity == "local"
        or sum(item.get("id") == identity for item in value) != 1
    ):
        raise LbError(
            "machine/server scope mismatch; no fallback allowed", EXIT_REFUSED
        )
    return identity


def resolve_binding_scope(binding):
    """Select one stable machine for all runtime calls in this operation."""
    machine = binding["machine"]
    if machine == "local" and "server" not in binding:
        return binding, None
    profiles = invoke("local", *scope_command(machine), **binding_server(binding))
    pinned = scope_machine(machine, binding.get("server"), profiles)
    if pinned == "local":
        return binding, None
    target = next(profile for profile in profiles if profile["id"] == pinned).get(
        "target"
    )
    return {**binding, "machine": pinned}, target


def binding_server(binding):
    server = binding.get("server")
    return {"server": server} if binding["machine"] == "local" and server not in (None, "default") else {}


def structured_output(stdout, args):
    value = json.loads(stdout)
    expected = list if args == ("machine", "list", "--json") else dict
    if not isinstance(value, expected):
        raise ValueError("unexpected Herdr response shape")
    return value


def invoke_native(argv, capture=False):
    """Preserve native bytes/stdio and lifetime for the transparent proxy."""
    return subprocess.run(["herdr", *argv], capture_output=capture)


def invoke(
    machine, *args, mutation=False, raw=False, server=None, process_timeout=30,
    explicit_default=False,
):
    if os.environ.get("HERDR_ENV") != "1":
        raise LbError(
            "Herdr operations require a managed caller (HERDR_ENV=1)", EXIT_REFUSED
        )
    command = ["herdr"]
    if machine != "local":
        command += ["--machine", machine]
    elif server is not None and (server != "default" or explicit_default):
        command += ["--session", server]
    try:
        result = subprocess.run(
            command + list(args), capture_output=True, text=True, timeout=process_timeout
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        message = (
            "control outcome unknown; inspect before any retry"
            if mutation
            else "Herdr read unavailable"
        )
        raise LbError(message, EXIT_REFUSED) from exc
    if result.returncode:
        # Keep arbitrary terminal contents and transport details out of errors.
        raise LbError(
            "Herdr command refused; "
            + (
                "inspect side effects before retry"
                if mutation
                else "check adapter capability and target"
            ),
            EXIT_REFUSED,
        )
    if raw:
        return result.stdout
    try:
        return structured_output(result.stdout, args)
    except ValueError as exc:
        raise LbError(
            "Herdr did not return structured output; reconcile before retry",
            EXIT_REFUSED,
        ) from exc


def session_identity(pane, agent):
    """Read native Herdr session references, never infer identity from a pane/PID."""
    identities = []
    for record in (pane, agent):
        reference = record.get("agent_session")
        if reference is not None:
            if (
                not isinstance(reference, dict)
                or not isinstance(reference.get("source"), str)
                or not reference["source"].strip()
                or not reference.get("agent")
                or reference["agent"] != record.get("agent")
                or reference["agent"] != agent.get("agent")
            ):
                return (
                    None,
                    "invalid session reference or session belongs to another agent",
                )
            if reference.get("kind") != "id":
                return (
                    None,
                    "runtime session reference is not an ID; a path is not a session ID",
                )
            identities.append(reference.get("value"))
        # Compatibility with adapters exposing the earlier flat representation.
        identities.extend(
            record[key]
            for key in ("session_id", "agent_session_id")
            if record.get(key) is not None
        )
    if not identities:
        return None, (
            "runtime session identity unavailable; inspect agent_session in `herdr agent get` "
            "and the agent's integration status; pane IDs cannot replace session IDs"
        )
    if any(not isinstance(value, str) or not value.strip() for value in identities):
        return None, "runtime session identity is empty or malformed"
    if len(set(identities)) != 1:
        return (
            None,
            "conflicting runtime session identities; inspect recipient before control",
        )
    return identities[0], None


def inspect(binding):
    machine, pane_id = binding["machine"], binding["pane_id"]
    scope = binding_server(binding)
    pane = invoke(machine, "pane", "get", pane_id, **scope).get("result", {}).get("pane", {})
    agent_error = None
    try:
        agent = (
            invoke(machine, "agent", "get", pane_id, **scope).get("result", {}).get("agent", {})
        )
    except LbError:
        agent, agent_error = (
            {},
            "agent recognition unavailable; pane observation retained",
        )
    output = invoke(
        machine,
        "pane",
        "read",
        pane_id,
        "--source",
        "recent-unwrapped",
        "--lines",
        "30",
        raw=True,
        **scope,
    )
    session, session_gap = session_identity(pane, agent)
    actual_agent = agent.get("name") or agent.get("agent_name") or agent.get("agent")
    current = {
        "machine": machine,
        "workspace_id": pane.get("workspace_id"),
        "tab_id": pane.get("tab_id"),
        "pane_id": pane.get("pane_id"),
        "agent_id": actual_agent,
        "session_id": session,
        "state": agent.get("agent_status", pane.get("agent_status", "unknown")),
        "cwd": agent.get("foreground_cwd", pane.get("foreground_cwd")),
        "output_digest": hashlib.sha256(output.encode()).hexdigest(),
    }
    mismatches = [
        k
        for k in (
            "machine",
            "workspace_id",
            "tab_id",
            "pane_id",
            "agent_id",
            "session_id",
        )
        if current[k] != binding[k]
    ]
    digest = hashlib.sha256(json.dumps(current, sort_keys=True).encode()).hexdigest()
    return {
        "observation": current,
        "observation_token": digest,
        "pane_output": output,
        "mismatches": mismatches,
        "live_verified": bool(session) and not mismatches and agent_error is None,
        "capability_gap": session_gap,
        "agent_recognition": agent_error,
    }


def control(
    binding,
    action,
    expected_session,
    expected_observation,
    message,
    dry_run,
    before_mutation=None,
):
    current = inspect(binding)
    if not current["live_verified"] or expected_session != binding["session_id"]:
        detail = (
            current.get("capability_gap") or "recipient/session differs from binding"
        )
        raise LbError(
            f"recipient/session mismatch or missing live identity; control refused: {detail}",
            EXIT_REFUSED,
        )
    if current["observation_token"] != expected_observation:
        raise LbError(
            "recipient/input observation changed; inspect again", EXIT_REFUSED
        )
    if current["observation"]["state"] not in {"idle", "done"}:
        raise LbError("recipient is not idle; control refused", EXIT_REFUSED)
    command = (
        ["agent", "prompt", binding["pane_id"], message]
        if action == "send"
        else ["pane", "close", binding["pane_id"]]
    )
    if dry_run:
        return {
            "dry_run": True,
            "action": action,
            "observation": current["observation"],
            "effect": "none",
        }
    if before_mutation is not None:
        before_mutation()
    receipt = invoke(binding["machine"], *command, mutation=True, **binding_server(binding))
    return {
        "dry_run": False,
        "action": action,
        "receipt": receipt,
        "effect": "transport operation only; not acknowledgement, task acceptance or dispatch closure",
    }


def validate_binding(item):
    for key in item:
        records.single_line(item[key], key)
    if not re.fullmatch(r"w[0-9A-Za-z]+", item["workspace_id"]):
        raise LbError("workspace must be its full stable ID", EXIT_USAGE)
    for key, prefix in (("tab_id", "t"), ("pane_id", "p")):
        if not re.fullmatch(
            re.escape(item["workspace_id"]) + ":" + prefix + r"[0-9A-Za-z]+", item[key]
        ):
            raise LbError(
                f"{key} must be workspace-qualified, never a list index", EXIT_USAGE
            )
    records.observed(item["observed_at"])
    return item


def binding_observation(binding, pane, agent):
    """Project observed native identity without filling gaps from the request."""
    from datetime import datetime, timezone

    session, gap = session_identity(pane, agent)
    if gap:
        raise LbError(gap, EXIT_REFUSED)
    observed = {
        "machine": binding["machine"],
        "server": binding["server"],
        "workspace_id": pane.get("workspace_id"),
        "tab_id": pane.get("tab_id"),
        "pane_id": pane.get("pane_id"),
        "agent_id": agent.get("name") or agent.get("agent_name") or agent.get("agent"),
        "session_id": session,
    }
    if any(not isinstance(v, str) or not v for v in observed.values()):
        raise LbError("incomplete observed binding", EXIT_REFUSED)
    result = {
        "binding": observed,
        "state": agent.get("agent_status", "unknown"),
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }
    from logbook_cli.wait_state import native_position

    position = native_position(agent)
    if position is not None:
        result.update(position)
        if type(agent.get("completion_seq")) is int:
            result["completion_seq"] = agent["completion_seq"]
    return result


def prompt_baseline(binding, receipt):
    """Read the native pre-submission position only from a matching prompt receipt."""
    result = receipt.get("result") if isinstance(receipt, dict) else None
    if not isinstance(result, dict) or result.get("type") != "agent_prompted":
        return None
    agent = result.get("agent")
    if not isinstance(agent, dict) or agent.get("agent_status") not in ("idle", "done"):
        return None
    try:
        observed = binding_observation(binding, agent, agent)
    except LbError:
        return None
    from logbook_cli.wait_state import native_position

    if observed["binding"] == binding:
        return native_position(observed)
    return None


def validate_session_binding(binding):
    keys = {
        "machine",
        "server",
        "workspace_id",
        "tab_id",
        "pane_id",
        "agent_id",
        "session_id",
    }
    if not isinstance(binding, dict) or set(binding) != keys:
        raise LbError(
            "binding requires complete machine/server/native identity", EXIT_USAGE
        )
    for key, value in binding.items():
        records.single_line(value, key)
        if len(value) > 512:
            raise LbError("binding field exceeds limit", EXIT_USAGE)
    validate_binding({**binding, "observed_at": "2000-01-01T00:00:00Z"})
    return binding


async def invoke_bounded(machine, *args, deadline, output_limit, server=None):
    """Bound both pipe buffers and child lifetime, including cancellation cleanup."""
    import asyncio
    import time

    if os.environ.get("HERDR_ENV") != "1" or deadline <= time.monotonic():
        raise LbError("managed caller and unexpired deadline required", EXIT_REFUSED)
    command = ["herdr"] + (["--machine", machine] if machine != "local" else [])
    if machine == "local" and server not in (None, "default"):
        command += ["--session", server]

    async def finish_owned(task):
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
        result = task.result()
        if cancelled:
            raise asyncio.CancelledError
        return result

    async def cleanup(process):
        if process.returncode is not None:
            return

        async def discard(stream):
            while await stream.read(16384):
                pass

        drains = [
            asyncio.create_task(discard(process.stdout)),
            asyncio.create_task(discard(process.stderr)),
        ]
        try:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), 1)
            except TimeoutError:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(process.wait(), 1)
                except TimeoutError as exc:
                    raise LbError(
                        "owned Herdr child cleanup unconfirmed", EXIT_REFUSED
                    ) from exc
        finally:
            for drain in drains:
                drain.cancel()
            await asyncio.gather(*drains, return_exceptions=True)

    spawn = asyncio.create_task(
        asyncio.create_subprocess_exec(
            *command,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    )
    try:
        process = await asyncio.shield(spawn)
    except asyncio.CancelledError:

        async def cleanup_spawn():
            process = await spawn
            await cleanup(process)

        await finish_owned(asyncio.create_task(cleanup_spawn()))
        raise
    except OSError as exc:
        raise LbError("Herdr read unavailable", EXIT_REFUSED) from exc

    async def read(stream):
        chunks, size = [], 0
        while True:
            chunk = await stream.read(16384)
            if not chunk:
                return b"".join(chunks)
            size += len(chunk)
            if size > output_limit:
                raise LbError("Herdr output exceeds limit", EXIT_REFUSED)
            chunks.append(chunk)

    readers = [
        asyncio.create_task(read(process.stdout)),
        asyncio.create_task(read(process.stderr)),
    ]
    try:
        async with asyncio.timeout(max(0, deadline - time.monotonic())):
            stdout, stderr = await asyncio.gather(*readers)
            code = await process.wait()
        if code:
            try:
                if (
                    args[:2] == ("agent", "wait")
                    and json.loads(stderr).get("error", {}).get("code") == "timeout"
                ):
                    return {"wait_timeout": True}
            except (ValueError, AttributeError):
                pass
            raise LbError("Herdr read unavailable", EXIT_REFUSED)
        try:
            return structured_output(stdout, args)
        except (ValueError, UnicodeError) as exc:
            raise LbError("Herdr returned invalid JSON", EXIT_REFUSED) from exc
    except TimeoutError as exc:
        raise LbError("Herdr read deadline expired", EXIT_REFUSED) from exc
    finally:

        async def finish_call():
            for reader in readers:
                if not reader.done():
                    reader.cancel()
            await asyncio.gather(*readers, return_exceptions=True)
            await cleanup(process)

        # A shared deadline and caller cancellation can arrive together. Defer
        # further cancellation until this call's readers and child are reaped.
        await finish_owned(asyncio.create_task(finish_call()))


def inspect_question(binding, request):
    """Read the explicitly configured native callback, never terminal text."""
    try:
        validate_session_binding(binding)
    except (LbError, ValueError, TypeError) as exc:
        raise LbError(
            "identity_missing: complete verified native binding required", EXIT_REFUSED
        ) from exc
    from logbook_cli.adapters import claude_questions

    return claude_questions.inspect(binding, request)


def submit_question(binding, request):
    from logbook_cli.adapters import claude_questions

    return claude_questions.submit(binding, request)


def confirm_question(binding, answer):
    from logbook_cli.adapters import claude_questions

    return claude_questions.confirm(binding, answer)


def answer_capabilities():
    from logbook_cli.adapters import claude_questions

    native = claude_questions.capabilities()
    if native is not None:
        return native
    return {
        "available": False,
        "reason": "native_question_protocol_unmapped",
        "confirmation": "unavailable",
        "transport_fallback": False,
    }
