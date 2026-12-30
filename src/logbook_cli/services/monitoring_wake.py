"""Authenticated lease, notice journal and first-action evidence for native wake."""

import hashlib
import json
import os
import subprocess
import time
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from logbook_cli import observation, unified
from logbook_cli.adapters import herdr, orca
from logbook_cli.adapters import monitoring_wake as adapter
from logbook_cli.document import EXIT_REFUSED, EXIT_USAGE, LbError
from logbook_cli.services import (
    agent_observation,
    async_monitoring,
    captain_handoff,
    orca_claim,
    orca_peer,
    run_ownership,
)
from logbook_cli.services.common import load

CHANNELS = ("tui-queue", "orca-mail", "orca-chat")


def utc():
    return datetime.now(timezone.utc)


def deny(message):
    raise LbError(message, EXIT_REFUSED)


def notice_open(event):
    record = event.get("notification", {})
    return record.get("state") in {"unknown", "submitted", "read"} or (
        record.get("transport_conflict") and not record.get("reconciliation")
    )


def register(root, log, input_file, token):
    doc = load(root, log, load_dependencies=False)
    value, current = async_monitoring.snapshot(doc)
    if current != token or not value:
        deny("configure targets and reread monitoring context")
    if any(notice_open(event) for event in value["events"]):
        deny("reconcile original wake notices before registering")
    payload = agent_observation._input(doc, input_file)
    if not isinstance(payload, dict):
        raise LbError("invalid native wake registration", EXIT_USAGE)
    channel = payload.get("channel")
    keys = {"channel", "expires_at", "basis"}
    if channel in ("orca-mail", "orca-chat"):
        keys |= {"orca_binding"}
    if (
        channel not in CHANNELS
        or set(payload) != keys
        or not isinstance(payload["basis"], str)
        or not payload["basis"].strip()
        or len(payload["basis"]) > 1024
    ):
        raise LbError("invalid native wake registration", EXIT_USAGE)
    expires = async_monitoring.date(payload["expires_at"])
    if not utc() < expires <= utc() + timedelta(hours=4):
        raise LbError("native wake lease must expire within four hours", EXIT_USAGE)
    authority = async_monitoring.scope(async_monitoring.run_scope(doc))
    if not authority["coordinator"]:
        deny("native wake requires a signed Run coordinator term")
    machine = run_ownership.machine_id()
    if machine != authority["coordinator"]["coordinator"]["machine_id"]:
        deny("native wake recipient is on another machine")
    peer = adapter.anchor("codex")
    if channel == "tui-queue":
        if value.get("inbox", {}).get("state", "stopped") != "stopped":
            deny("register the native TUI before starting its inbox")
        identity = run_ownership.caller()
        if (
            identity != authority["coordinator"]["coordinator"]
            or identity["runtime"] != "codex"
        ):
            deny("registration must originate in the signed Codex TUI coordinator")
        exe = adapter.executable(orca_peer.process_executable(peer["pid"]))
        if orca_peer.process_executable(peer["pid"]) != exe["path"]:
            deny(
                "queue requires the original native Codex binary, without a launcher wrapper"
            )
        home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).resolve()
        directory = orca_peer.process_directory(peer)
        if not doc.path.resolve().is_relative_to(
            directory
        ) or not Path.cwd().resolve().is_relative_to(directory):
            deny(
                "Run and registering tool must be under the original Codex working directory"
            )
        recipient = {"identity": identity, "cwd": str(directory), "home": str(home)}
        active, _ = adapter.codex_journal(
            identity["session_id"], recipient["cwd"], home
        )
        if active is None or not active["id"]:
            deny("registration must originate during a native TUI turn")
        baseline = active["id"]
    else:
        recipient = payload["orca_binding"]
        try:
            orca.validate_binding(recipient)
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise LbError("invalid Orca native descriptor", EXIT_USAGE) from exc
        if recipient["runtime_locator"]["recipient"]["kind"] != "chat":
            deny("Orca native wake requires a structured chat")
        enrollment = require_enrollment(value, channel, recipient, authority)
        exe = enrollment.get("cli")
        if not exe:
            deny("re-arm Orca enrollment with the coordinator's pinned CLI")
        adapter.verify_executable(exe)
        orca_peer.require_anchor(peer, recipient)
        orca.inspect(recipient, exe["path"])
        exclusive_orca(exe["path"], recipient)
        if orca.native_agent(recipient, exe["path"]) != "codex":
            deny("Orca registration requires a native Codex chat")
        transcript = orca.transcript(recipient, exe["path"])
        if transcript["source"] != "chat" or transcript["state"] != "working":
            deny("registration must originate during the native chat turn")
        baseline = orca_claim.preparation_prefix(transcript)
    lease_id = uuid4().hex
    registration = {
        "id": lease_id,
        "channel": channel,
        "recipient": recipient,
        "peer": peer,
        "authority": authority,
        "expires_at": expires.isoformat(),
        "cli": exe,
        "build": async_monitoring.cli_identity().implementation,
        "baseline": baseline,
        "basis": payload["basis"],
        "revision": value["revision"],
        "machine": machine,
    }

    def save(value):
        if any(notice_open(event) for event in value["events"]):
            deny("original wake notice state changed")
        if channel == "tui-queue":
            if value.get("inbox", {}).get("state", "stopped") != "stopped":
                deny("register the native TUI before starting its inbox")
            value["wake_registration"] = registration
        else:
            enrollment = require_enrollment(value, channel, recipient, authority)
            stage_candidate(enrollment, registration)

    def guard(run):
        async_monitoring.require_scope(run, authority)

    if channel == "tui-queue":
        exclusive_tui(recipient["identity"], value["targets"])
        with observation.listener_lock(doc):
            _, version = observation._change(doc, token, save, guard=guard)
    else:
        current, version = observation._change(doc, token, save, guard=guard)
        async_monitoring.control(current["inbox"], b"rescan", timeout=0.5)
    return {
        "lease_id": lease_id,
        "registration_state": "registered" if channel == "tui-queue" else "provisional",
        "final_assistant_marker": marker(registration),
        "version_token": version,
    }


def stage_candidate(enrollment, registration):
    # A caller with matching cwd supplies a challenge candidate, not a lease.
    # Only the exact host transcript can promote it. A different local caller
    # cannot reserve the enrollment by being first.
    peers = enrollment.setdefault("candidates", [])
    peers[:] = [
        peer
        for peer in peers
        if peer["peer"] != registration["peer"]
        and async_monitoring.date(peer["expires_at"]) > utc()
    ]
    peers.append(registration)


def marker(registration):
    return "lb wake ready " + registration["id"]


def require_enrollment(value, channel, recipient, authority):
    holder = value.get("inbox", {})
    enrollment = holder.get("wake", {})
    if (
        holder.get("state") != "ready"
        or holder.get("scope") != authority
        or enrollment.get("channel") != channel
        or enrollment.get("recipient") != recipient
        or enrollment.get("registration") is not None
    ):
        deny("Orca chat requires its exact pre-armed coordinator enrollment")
    return enrollment


def workspace_lock(grant):
    recipient = grant["recipient"]
    if grant["channel"] == "tui-queue":
        identity = recipient["identity"]
        key = [
            "herdr",
            identity["machine_id"],
            identity["socket"],
            identity["workspace_id"],
        ]
    else:
        locator = recipient["runtime_locator"]
        key = [
            "orca",
            locator["environment"],
            locator["runtime_id"],
            locator["worktree_id"],
        ]
    return captain_handoff.lock(
        captain_handoff.authority(create=True),
        "monitoring-workspace-" + unified.digest(key),
    )


def exclusive_tui(identity, targets):
    snapshot = captain_handoff.snapshot(identity["server"])
    workspace = identity["workspace_id"]
    expected = {identity["pane_id"]} | {
        item["binding"]["pane_id"]
        for item in targets
        if item["binding"]["workspace_id"] == workspace
        and item["binding"]["server"] == identity["server"]
        and item["binding"]["machine"] == "local"
    }
    panes = snapshot.get("panes")
    if not isinstance(panes, list) or any(not isinstance(row, dict) for row in panes):
        deny("TUI workspace inventory unavailable")
    actual = [
        row.get("pane_id") for row in panes if row.get("workspace_id") == workspace
    ]
    if set(actual) != expected or len(actual) != len(expected):
        deny("TUI workspace contains unbound panes or is incomplete")


def exclusive_orca(executable, recipient):
    selector = orca.notification_selector(executable, recipient)
    runtime, result = orca.request(executable, "agent", "list", "--worktree", selector)
    agents = orca.rows(result, "agents")
    expected = recipient["runtime_locator"]
    if (
        runtime != expected["runtime_id"]
        or result.get("truncated") is not False
        or len(agents) != 1
        or agents[0].get("kind") != "chat"
        or orca.identity(agents[0].get("orcaSessionId")) != recipient["session_id"]
        or agents[0].get("worktreeId") != expected["worktree_id"]
    ):
        deny("Orca workspace must contain only the exact enrolled chat")
    runtime, terminals = orca.request(
        executable, "terminal", "list", "--worktree", selector, "--limit", "2"
    )
    if (
        runtime != expected["runtime_id"]
        or terminals.get("truncated") is not False
        or orca.rows(terminals, "terminals")
    ):
        deny("Orca workspace has other terminals or its topology is incomplete")


def authenticate(registration, root, *, same_caller=False):
    if not orca_peer.live_anchor(registration["peer"]):
        deny("original native wake process changed")
    path = adapter.verify_executable(registration["cli"])
    recipient = registration["recipient"]
    if registration["channel"] == "tui-queue":
        identity = recipient["identity"]
        if same_caller and (
            run_ownership.caller() != identity
            or adapter.anchor("codex") != registration["peer"]
        ):
            deny("caller is not the registered original TUI")
        pane, agent = captain_handoff.live_agent(
            identity["server"], identity["pane_id"]
        )
        if (
            captain_handoff.server_identity(identity["server"])["socket"]
            != identity["socket"]
            or agent["session_id"] != identity["session_id"]
            or agent["runtime"] != identity["runtime"]
            or any(
                pane.get(k) != identity[k]
                for k in ("workspace_id", "tab_id", "pane_id")
            )
        ):
            deny("TUI wake identity or server changed")
    else:
        if same_caller:
            orca_peer.require_anchor(registration["peer"], recipient)
        orca.inspect(recipient, path)
        if orca.native_agent(recipient, path) != "codex":
            deny("Orca native agent changed")
    return path


def ready(registration, doc, targets, *, opening=False):
    if async_monitoring.date(registration["expires_at"]) <= utc():
        deny("native wake authorization expired")
    path = authenticate(registration, doc.root)
    recipient = registration["recipient"]
    if registration["channel"] == "tui-queue":
        active, last = adapter.codex_journal(
            recipient["identity"]["session_id"], recipient["cwd"], recipient["home"]
        )
        if active is not None or not last or not last["completed"]:
            deny("TUI is busy or its completed turn is unverified")
        identity = recipient["identity"]
        exclusive_tui(identity, targets)
        native = herdr.invoke(
            "local",
            "agent",
            "get",
            identity["pane_id"],
            server=identity["server"],
            process_timeout=4,
        )
        agent = native.get("result", {}).get("agent", {})
        if (
            any(
                agent.get(key) != identity[key]
                for key in ("workspace_id", "tab_id", "pane_id")
            )
            or agent.get("agent_status") not in {"idle", "done"}
            or agent.get("launch_pending") is True
            or agent.get("interactive_ready") is False
        ):
            deny("TUI native idle state is unverified")
        if opening and (
            last["id"] != registration["baseline"]
            or last["final"] != marker(registration)
        ):
            deny("original TUI registration turn did not complete with the marker")
        return path, last["id"]
    exclusive_orca(path, recipient)
    snapshot = orca.transcript(recipient, path)
    if snapshot["source"] != "chat" or snapshot["state"] != "done":
        deny("Orca chat is busy or its completed turn is unverified")
    if opening:
        proof = orca_claim.require_reply(
            snapshot,
            registration["baseline"],
            recipient["session_id"],
            marker(registration),
        )
        if any(
            row["role"] in {"user", "assistant"}
            for row in snapshot["entries"][proof["position"] + 1 :]
        ):
            deny("Orca registration marker is not the exact final reply")
    return path, orca_claim.prefix(snapshot)


def authorize(doc, value, channel, recipient_file):
    authority = async_monitoring.scope(async_monitoring.run_scope(doc))
    if authority["coordinator"] is None:
        deny("native wake requires the existing signed Run coordinator term")
    if channel == "tui-queue":
        registration = value.get("wake_registration")
        if (
            recipient_file is not None
            or not registration
            or registration["channel"] != channel
            or registration["revision"] != value["revision"]
            or registration["build"] != async_monitoring.cli_identity().implementation
            or registration["authority"] != authority
            or async_monitoring.date(registration["expires_at"]) <= utc()
        ):
            deny("native queue requires current registration from the original TUI")
        recipient = registration["recipient"]
        authenticate(registration, doc.root, same_caller=True)
        exclusive_tui(recipient["identity"], value["targets"])
        return {
            "channel": channel,
            "recipient": recipient,
            "registration": registration,
        }
    if recipient_file is None:
        deny("Orca native delivery requires the approved native recipient descriptor")
    recipient = agent_observation._input(doc, recipient_file)
    try:
        orca.validate_binding(recipient)
        if recipient["runtime_locator"]["recipient"]["kind"] != "chat":
            deny("Orca enrollment requires an exact structured chat")
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise LbError("invalid Orca native recipient descriptor", EXIT_USAGE) from exc
    trusted = adapter.executable(orca.configured_executable(doc.root))
    exe = adapter.verify_executable(trusted)
    orca.inspect(recipient, exe)
    if orca.native_agent(recipient, exe) != "codex":
        deny("Orca enrollment requires a native Codex chat")
    exclusive_orca(exe, recipient)
    return {
        "channel": channel,
        "recipient": recipient,
        "registration": None,
        "cli": trusted,
    }


def verify_grant(doc, holder, lease=None):
    grant = holder["wake"]
    if lease is None:
        lease = grant.get("registration")
    if (
        not lease
        or lease["authority"] != holder["scope"]
        or lease["build"] != holder["build"]
        or lease["revision"] != holder["revision"]
        or lease["channel"] != grant["channel"]
        or lease["recipient"] != grant["recipient"]
        or grant["channel"].startswith("orca-")
        and lease["cli"] != grant.get("cli")
    ):
        deny("original native wake registration is missing or changed")


def location(grant, event_id, notice_id):
    return "lb monitoring " + json.dumps(
        {
            "run": grant["authority"]["run_id"],
            "event": event_id,
            "notice": notice_id,
            "reason": "pending_event",
        },
        separators=(",", ":"),
        sort_keys=True,
    )


def recovery_targets(value):
    return [
        event["observation"]["binding"]
        for event in async_monitoring.recovery_blockers(value)
        if event.get("observation", {}).get("kind") == "observation_gap"
    ]


def eligible_events(value):
    targets = [target["binding"] for target in value["targets"]]
    gaps = recovery_targets(value)
    return [
        event
        for event in value["events"]
        if event["handling"] == "pending"
        and event.get("notification", {}).get("state") in {None, "not_submitted"}
        and event.get("attribution") not in {"pending", "disputed"}
        and not event.get("possible_native_overlap")
        and event["observation"].get("binding") in targets
        and event["observation"].get("binding") not in gaps
        and event["observation"].get("source") in {"bound_receipt", "inbox_deadline"}
    ]


def require_event_operation(run, event):
    from logbook_cli.services.monitoring_inbox import require_operation

    fact = event["observation"]
    if fact["source"] == "bound_receipt":
        require_operation(run, fact["binding"], fact["operation_id"])


def propose(value, generation, baseline, permitted):
    holder = async_monitoring.owned(value, generation)
    if holder["state"] != "ready" or not holder.get("wake"):
        return None
    lease = holder["wake"]["registration"]
    if any(notice_open(event) for event in value["events"]):
        return None
    eligible = [event for event in eligible_events(value) if event["id"] in permitted][
        :64
    ]
    if not eligible:
        return None
    lead, notice_id = eligible[0]["id"], uuid4().hex
    message = location(lease, lead, notice_id)
    record = {
        "id": notice_id,
        "lead": lead,
        "lease_id": lease["id"],
        "state": "unknown",
        "baseline": baseline,
        "offered_at": utc().isoformat(),
        "offered_monotonic_ns": time.monotonic_ns(),
    }
    # Only the lead Event owns the transcript prefix. Followers point at
    # this durable intent, so a large batch does not duplicate evidence.
    for index, event in enumerate(eligible):
        if previous := event.get("notification"):
            event.setdefault("notification_history", []).append(previous)
        event["notification"] = (
            record
            if index == 0
            else {k: v for k, v in record.items() if k != "baseline"}
        )
    return notice_id, message


def check_channel(doc, holder, targets):
    grant = holder["wake"]
    lease = grant.get("registration")
    if not lease:
        choices = grant.get("candidates")
        if not choices:
            deny("awaiting_original_registration")
        if not grant.get("cli"):
            deny("re-arm Orca enrollment with the coordinator's pinned CLI")
        path = adapter.verify_executable(grant["cli"])
        snapshot = orca.transcript(grant["recipient"], path)
        if snapshot["state"] != "done":
            deny("Orca chat is busy or its completed registration turn is unverified")
        last = next(
            (
                row
                for row in reversed(snapshot["entries"])
                if row["role"] in {"user", "assistant"}
            ),
            {},
        )
        lease = next(
            (
                candidate
                for candidate in choices
                if last.get("role") == "assistant"
                and last.get("text") == marker(candidate)
            ),
            None,
        )
        if not lease:
            deny("the exact Orca chat has no completed registration challenge")
    verify_grant(doc, holder, lease)
    path, baseline = ready(lease, doc, targets, opening=not grant.get("verified"))
    return lease, path, baseline


def reconcile_senders(doc, value, version, guard):
    grant = value["inbox"].get("wake", {})
    lease = grant.get("registration")
    if not lease:
        return value, version
    updated = {}
    for record in async_monitoring.stop_blockers(value):
        sender = record["sender"]
        try:
            trusted = grant.get("cli") or adapter.executable(
                orca.configured_executable(doc.root)
            )
            path = adapter.verify_executable(trusted)
            if not sender.get("sender_handle"):
                located = orca.locate_sender(path, lease["recipient"], sender)
                if not located:
                    continue
                sender = sender | located
            cleanup = orca.sender_cleanup(path, lease["recipient"], sender)
        except (LbError, OSError):
            cleanup = "unverified"
        updated[record["id"]] = sender | {"cleanup": cleanup}

    def save(current):
        for event in current["events"]:
            record = event.get("notification", {})
            if record.get("id") in updated and "sender" in record:
                record["sender"] = updated[record["id"]]

    return observation._change(doc, version, save, guard=guard)


def send(doc, generation, *, fence=None):
    value, _ = async_monitoring.snapshot(doc)
    holder = async_monitoring.owned(value, generation)
    if holder["state"] != "ready" or not holder.get("wake"):
        return
    if async_monitoring.stop_blockers(value):
        return
    if holder["wake"].get("verified") and not eligible_events(value):
        # TUI owner hints and explicit recovery can refresh a blocked channel.
        if not holder.get("wake_blocked"):
            return

    def guard(run):
        async_monitoring.require_scope(run, holder["scope"])

    # Probes do not admit a send. Stop can fence the generation during them.
    try:
        lease, path, baseline = check_channel(doc, holder, value["targets"])
    except (LbError, OSError, ValueError, KeyError) as error:
        reason = (
            error.message
            if isinstance(error, LbError)
            else "native wake evidence unavailable"
        )

        def blocked(current):
            active = async_monitoring.owned(current, generation)
            if active["state"] == "ready" and active["wake"] == holder["wake"]:
                active["wake_blocked"] = reason
                active["wake"]["checked_at"] = utc().isoformat()

        observation._change(doc, None, blocked, guard=guard)
        return

    planned = []
    permitted = {}
    with run_ownership.transport_fence(doc):
        run = async_monitoring.run_scope(doc)
        guard(run)
        for event in eligible_events(value):
            try:
                require_event_operation(run, event)
            except LbError:
                continue
            permitted[event["id"]] = event

        def intent(current):
            active = async_monitoring.owned(current, generation)
            if (
                (fence and fence[1].is_set())
                or active["state"] != "ready"
                or active["wake"] != holder["wake"]
            ):
                return
            active.pop("wake_blocked", None)
            active["wake"].update(
                registration=lease, verified=True, checked_at=utc().isoformat()
            )
            active["wake"].pop("candidates", None)
            if async_monitoring.stop_blockers(current):
                return
            if result := propose(current, generation, baseline, permitted):
                planned.append(result)

        def admit(run):
            guard(run)
            if planned:
                for event in permitted.values():
                    require_event_operation(run, event)

        observation._change(doc, None, intent, guard=admit)
        if not planned:
            return
        notice_id, message = planned[0]
        recipient = lease["recipient"]

        def not_submitted(current):
            for event in current["events"]:
                record = event.get("notification", {})
                if record.get("id") == notice_id and record["state"] == "unknown":
                    record.update(state="not_submitted", reason="pre_send_gate_closed")
            active = async_monitoring.owned(current, generation)
            active["wake_blocked"] = "pre_send_gate_closed"
            active["wake"]["checked_at"] = utc().isoformat()

        try:
            latest, _ = async_monitoring.snapshot(doc)
            if async_monitoring.owned(latest, generation)["state"] != "ready":
                deny("native wake listener stopped before submission")
            path, current_baseline = ready(lease, doc, latest["targets"])
            if current_baseline != baseline:
                deny("native turn changed before submission")

            def admit_invocation(current):
                active = async_monitoring.owned(current, generation)
                gaps = recovery_targets(current)
                batch = [
                    row
                    for row in current["events"]
                    if row.get("notification", {}).get("id") == notice_id
                ]
                if (
                    active["state"] != "ready"
                    or not batch
                    or any(
                        row["handling"] != "pending"
                        or row["observation"]["binding"] in gaps
                        for row in batch
                    )
                ):
                    deny("native invocation was fenced before submission")
                for row in batch:
                    row["notification"]["phase"] = "admitted"

            with fence[0] if fence else nullcontext():
                if fence and fence[1].is_set():
                    deny("subscription failed before native submission")
                observation._change(doc, None, admit_invocation, guard=admit)
            # Stop takes the exclusive side after this shared fence releases.
        except (OSError, ValueError, KeyError, LbError):
            observation._change(doc, None, not_submitted, guard=guard)
            return

        def save_sender(sender):
            def save(current):
                for event in current["events"]:
                    record = event.get("notification", {})
                    if record.get("id") == notice_id and record["lead"] == event["id"]:
                        record["sender"] = sender

            observation._change(doc, None, save, guard=guard)

        try:
            transport = {
                "tui-queue": adapter.queue,
                "orca-chat": adapter.direct,
                "orca-mail": lambda path, target, body: adapter.mail(
                    path, target, body, notice_id, save_sender
                ),
            }[lease["channel"]]
            outcome = transport(path, recipient, message)
        except (OSError, subprocess.SubprocessError, LbError, ValueError, KeyError):
            return  # Durable unknown, no retry on lost or ambiguous outcome.

        def admitted(current):
            if outcome["state"] == "not_submitted":
                active = async_monitoring.owned(current, generation)
                active["wake_blocked"] = "pre_send_gate_closed"
                active["wake"]["checked_at"] = utc().isoformat()
            for event in current["events"]:
                record = event.get("notification", {})
                if record.get("id") == notice_id:
                    if record["state"] in {"read", "handled"}:
                        if record.get("mail_id") not in {
                            None,
                            outcome.get("message_id"),
                        }:
                            record["transport_conflict"] = True
                        record["transport"] = outcome
                    else:
                        record.update(state=outcome["state"], transport=outcome)

        observation._change(doc, None, admitted, guard=guard)
    if "request_id" in outcome:
        try:
            evidence = adapter.wait_direct(path, recipient, outcome["request_id"])
        except (OSError, subprocess.SubprocessError, ValueError, LbError):
            return

        def waited(value):
            for event in value["events"]:
                notification = event.get("notification", {})
                if (
                    notification.get("id") == notice_id
                    and notification.get("lead") == event["id"]
                ):
                    notification["native_wait"] = {
                        name: evidence[name]
                        for name in ("status", "state", "turn", "outcome")
                        if evidence.get(name)
                        in ("done", "own", "shared", "success", "failed")
                    }

        observation._change(doc, None, waited, guard=guard)
        return (
            evidence.get("state", evidence.get("status")) == "done"
            and evidence.get("turn") == "own"
        )
    return False


def read_notice(doc, lease, record):
    path = authenticate(lease, doc.root, same_caller=True)
    recipient = lease["recipient"]
    message = location(lease, record["lead"], record["id"])
    if lease["channel"] == "tui-queue":
        active, _ = adapter.codex_journal(
            recipient["identity"]["session_id"], recipient["cwd"], recipient["home"]
        )
        if (
            not active
            or not active["id"]
            or hashlib.sha256(message.encode()).hexdigest() not in active["inputs"]
        ):
            deny("the original TUI turn has no matching native queue input")
        return active["id"]
    snapshot = orca.transcript(recipient, path)
    if snapshot["source"] != "chat":
        deny("the native Orca chat cannot be attributed")
    offset = orca_claim.continuation_offset(snapshot, record["baseline"])
    inputs = [row for row in snapshot["entries"][offset:] if row["role"] == "user"]
    if (
        not inputs
        or snapshot["state"] != "working"
        or message not in inputs[-1]["text"].splitlines()
    ):
        deny("the original native chat turn has no matching notice input")
    turn = unified.digest(inputs[-1])
    if lease["channel"] == "orca-mail":
        sender = record.get("sender", {}).get("sender_handle")
        if not sender:
            deny("original Orca mail sender has not been recorded")
        adapter.mail_input(
            path,
            recipient,
            sender,
            record.get("mail_id") or record.get("transport", {}).get("message_id"),
            inputs[-1],
            message,
        )
        deny("native Orca mail source is unverified")
    return turn


def consume(
    root,
    log,
    event_id,
    notice_id,
    token,
    action_id=None,
    target_id=None,
    action=None,
    input_file=None,
):
    from contextlib import nullcontext

    doc = load(root, log, load_dependencies=False)
    value, current = async_monitoring.snapshot(doc)
    if token != current:
        deny("version_conflict: reread monitoring context")
    rows = {event["id"]: event for event in value.get("events", [])}
    lead = rows.get(event_id)
    holder = value.get("inbox", {})
    lease = holder.get("wake", {}).get("registration")
    record = lead.get("notification", {}) if lead else {}
    if (
        not lease
        or record.get("state") in {"retired", "not_submitted"}
        or record.get("transport_conflict")
        or any(
            (record.get(k) != v)
            for k, v in (
                ("id", notice_id),
                ("lead", event_id),
                ("lease_id", lease["id"]),
            )
        )
    ):
        deny("original native notice not found")
    verify_grant(doc, holder, lease)
    turn = read_notice(doc, lease, record)
    selected = []
    if action_id is not None:
        target = rows.get(target_id)
        note = target.get("notification", {}) if target else {}
        if (
            note.get("id") != notice_id
            or note.get("turn") != turn
            or not note.get("read_at")
        ):
            deny("read the original native notice before taking its action")
        payload = agent_observation._input(doc, input_file)
        agent_observation.validate_event_action(payload, action_id, action)
        lock = observation.action_lock(doc, target["observation"]["binding"])
    else:
        payload = None
        lock = nullcontext()

    def accept(current):
        for row in current["events"]:
            note = row.get("notification", {})
            if note.get("id") != notice_id or note["state"] == "retired":
                continue
            if note.get("turn") not in (None, turn):
                deny("notice was already claimed by a different turn")
            if action_id is None:
                if note["state"] != "handled":
                    note.setdefault("read_at", utc().isoformat())
                    note.setdefault("read_monotonic_ns", time.monotonic_ns())
                    note.update(state="read", turn=turn)
                selected.append(row)
            elif row["id"] == target_id:
                previous = next(
                    (a for a in row["history"] if a["id"] == action_id), None
                )
                if previous is not None and previous.get("wake_attempt") != notice_id:
                    deny("action ID was already used outside this native notice")
                observation.event_transition(
                    current, target_id, action_id, action, payload
                )
                entry = next(a for a in row["history"] if a["id"] == action_id)
                entry["wake_attempt"] = notice_id
                note.setdefault(
                    "first_action",
                    {
                        "id": action_id,
                        "at": entry["at"],
                        "monotonic_ns": time.monotonic_ns(),
                    },
                )
                note["state"] = "handled"
                selected.append(row)
        if not selected:
            deny("no matching Event in the claimed native notice")

    with lock:
        value, version = observation._change(
            doc,
            token,
            accept,
            guard=lambda run: async_monitoring.require_scope(run, lease["authority"]),
        )
    if action_id is not None:
        async_monitoring.control(value["inbox"], b"rescan", timeout=0.5)
    return {"events": selected, "version_token": version}


def retire(root, log, event_id, notice_id, token, basis):
    """Keep uncertain delivery evidence while closing its automatic path."""
    if not basis.strip() or len(basis) > 1024 or any(c in basis for c in "\r\n"):
        raise LbError(
            "native wake reconciliation needs a bounded evidence basis", EXIT_USAGE
        )
    doc = load(root, log, load_dependencies=False)
    run = async_monitoring.run_scope(doc)
    authority = async_monitoring.scope(run)
    if authority["coordinator"] is None:
        deny("native wake reconciliation requires the signed Run coordinator")
    run_ownership.require_coordinator(run)

    def finish(value):
        rows = [
            event["notification"]
            for event in value["events"]
            if event.get("notification", {}).get("id") == notice_id
            and event["notification"]["lead"] == event_id
        ]
        if not rows:
            deny("unknown native notice")
        for record in rows:
            if record.get("transport_conflict"):
                record["reconciliation"] = basis
            if record["state"] in {"unknown", "submitted", "read"}:
                record.update(
                    state="retired",
                    previous_state=record["state"],
                    reconciliation=basis,
                )

    with run_ownership.transport_fence(doc, changing_owner=True):
        value, version = observation._change(
            doc,
            token,
            finish,
            guard=lambda run: async_monitoring.require_scope(run, authority),
        )
    async_monitoring.control(value.get("inbox", {}), b"rescan", timeout=0.5)
    return {"state": "retained_for_manual_handling", "version_token": version}
