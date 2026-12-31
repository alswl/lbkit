"""Authenticated lease, notice journal and first-action evidence for native wake."""

import hashlib
import json
import os
import subprocess
import time
from contextlib import ExitStack, nullcontext
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from logbook_cli import observation, unified
from logbook_cli.adapters import codex_queue, herdr, orca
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
ORCA_CHALLENGE_LIMIT = 4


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
    if channel == "tui-queue" and "codex_socket" in payload:
        keys.add("codex_socket")
        if not isinstance(payload["codex_socket"], str) or not payload["codex_socket"]:
            raise LbError("invalid Codex App Server socket descriptor", EXIT_USAGE)
    if channel == "tui-queue" and "trusted_local" in payload:
        keys.add("trusted_local")
        if payload["trusted_local"] is not True or "codex_socket" in payload:
            raise LbError("trusted_local requires the plain TUI queue", EXIT_USAGE)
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
    native_journal = None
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
        native_journal = adapter.journal_record(
            adapter.locate_codex_journal(identity["session_id"], home),
            identity["session_id"],
            recipient["cwd"],
        )
        active, _ = adapter.bound_journal(native_journal)
        if active is None or not active["id"]:
            deny("registration must originate during a native TUI turn")
        baseline = active["id"]
        if socket_path := payload.get("codex_socket"):
            recipient["journal_path"] = native_journal["path"]
            recipient["app_server"] = codex_queue.socket_record(socket_path, home)
            with codex_queue.app_server(recipient, exe["path"]) as (connection, server):
                codex_queue.verify_registration(connection, recipient, active)
                codex_queue.check_queue(connection, recipient)
            recipient["app_server"]["peer"] = server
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
        orca_peer.require_desktop_provider(peer, exe["path"])
        orca.inspect(recipient, exe["path"])
        exclusive_orca(exe["path"], recipient)
        place = orca.native_place(recipient, exe["path"])
        chat_place = place.get("paneKey")
        if (
            place["agent"] != "codex"
            or not isinstance(chat_place, str)
            or not chat_place
        ):
            deny("Orca registration requires a native Codex chat")
        transcript = orca.transcript(recipient, exe["path"])
        if transcript["source"] != "chat" or transcript["state"] != "working":
            deny("registration must originate during the native chat turn")
        baseline = orca_claim.preparation_prefix(transcript)
        user_row = transcript["entries"][baseline["count"] - 1]
        native_journal, turn = adapter.bind_orca_journal(
            peer, recipient["work_context"]["working_directory"], user_row["text"]
        )
        baseline["native_turn"] = turn
        baseline["chat_place"] = chat_place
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
    if native_journal is not None:
        registration["native_journal"] = native_journal
    if payload.get("trusted_local") is True:
        registration["trusted_local"] = True
    if channel != "tui-queue":
        registration["challenge_until"] = min(
            expires, utc() + timedelta(minutes=2)
        ).isoformat()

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
    peers = enrollment.setdefault("candidates", [])
    peers[:] = [
        peer
        for peer in peers
        if peer["peer"] != registration["peer"]
        and peer.get("challenge_until")
        and async_monitoring.date(peer["challenge_until"]) > utc()
        and orca_peer.live_anchor(peer["peer"])
    ]
    if len(peers) >= ORCA_CHALLENGE_LIMIT:
        deny("Orca challenge capacity is temporarily exhausted")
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
        place = orca.native_place(recipient, path)
        original = registration["baseline"].get("chat_place")
        if (
            place["agent"] != "codex"
            or not original
            or place.get("paneKey") != original
        ):
            deny("Orca native agent changed")
    return path


def ready(registration, doc, targets, *, opening=False):
    if async_monitoring.date(registration["expires_at"]) <= utc():
        deny("native wake authorization expired")
    path = authenticate(registration, doc.root)
    recipient = registration["recipient"]
    if registration["channel"] == "tui-queue":
        if journal := registration.get("native_journal"):
            active, last = adapter.bound_journal(journal)
        else:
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
        if recipient.get("app_server"):
            with codex_queue.app_server(recipient, path) as (connection, _):
                codex_queue.thread(connection, recipient, "idle")
                codex_queue.check_queue(connection, recipient)
        return path, last["id"]
    exclusive_orca(path, recipient)
    snapshot = orca.transcript(recipient, path)
    if snapshot["source"] != "chat" or snapshot["state"] != "done":
        deny("Orca chat is busy or its completed turn is unverified")
    if not registration.get("native_journal"):
        deny("re-register the exact Orca chat with native Codex journal evidence")
    active, last = adapter.bound_journal(registration["native_journal"])
    if active is not None or not last or not last["completed"] or not last["id"]:
        deny("Orca native Codex turn has not been verified idle")
    if opening:
        if async_monitoring.date(registration["challenge_until"]) <= utc():
            deny("original Orca registration challenge expired")
        proof = orca_claim.require_reply(
            snapshot,
            registration["baseline"],
            recipient["session_id"],
            marker(registration),
        )
        if any(
            row.get("role") in {"user", "assistant"}
            for row in snapshot["entries"][proof["position"] + 1 :]
        ):
            deny("Orca registration marker is not the exact final reply")
        if last["id"] != registration["baseline"]["native_turn"] or last[
            "final"
        ] != marker(registration):
            deny(
                "original Orca candidate's Codex turn did not complete with its own marker"
            )
    return path, orca_claim.prefix(snapshot) | {"native_turn": last["id"]}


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
    holder = value.get("inbox", {})
    failed = holder.get("failed_targets", []) if holder.get("state") == "ready" else []
    return [value["targets"][i]["binding"] for i in failed] + [
        event["observation"]["binding"]
        for event in async_monitoring.recovery_blockers(value)
        if event.get("observation", {}).get("kind") == "observation_gap"
    ]


def eligible_events(value):
    if observation.compact_gap_pending(value):
        return []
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
                if row.get("role") in {"user", "assistant"}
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


def attributable_route(lease):
    return lease["channel"] == "orca-chat" or (
        lease["channel"] == "tui-queue"
        and (
            bool(lease["recipient"].get("app_server"))
            or lease.get("trusted_local") is True
        )
    )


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


def send(doc, generation, *, fence=None, recheck=False, count=lambda _: None):
    if fence and fence[1].is_set():
        return
    value, _ = async_monitoring.snapshot(doc)
    holder = async_monitoring.owned(value, generation)
    if holder["state"] != "ready" or not holder.get("wake"):
        return
    if async_monitoring.stop_blockers(value):
        return
    pending_direct = next(
        (
            event
            for event in value["events"]
            if (notice := event.get("notification", {})).get("lead") == event["id"]
            and notice_open(event)
            and not notice.get("transport_conflict")
            and notice.get("transport", {}).get("request_id")
            and not notice.get("native_turn_proven")
        ),
        None,
    )
    if pending_direct and not (fence and fence[1].is_set()):
        lease = holder["wake"].get("registration")
        if lease and lease["channel"] == "orca-chat":
            count("direct_wait_checks")
            return reconcile_direct(doc, holder, lease, pending_direct)
    if holder["wake"].get("verified") and not eligible_events(value):
        # TUI owner hints and explicit recovery can refresh a blocked channel.
        if not recheck and not holder.get("wake_blocked"):
            return

    def guard(run):
        async_monitoring.require_scope(run, holder["scope"])

    # Probes do not admit a send. Stop can fence the generation during them.
    try:
        count("native_gate_checks")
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
            trial = active["wake"].get("submission_probe") and not active["wake"].get(
                "probe_consumed"
            )
            if async_monitoring.stop_blockers(current) or not (
                attributable_route(lease) or trial
            ):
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

        def not_submitted(
            current, reason="pre_send_gate_closed", phase="revoked_before_call"
        ):
            for event in current["events"]:
                record = event.get("notification", {})
                if record.get("id") == notice_id and record["state"] == "unknown":
                    record.update(
                        state="not_submitted",
                        phase=phase,
                        reason=reason,
                    )
            active = async_monitoring.owned(current, generation)
            active["wake_blocked"] = reason
            active["wake"]["checked_at"] = utc().isoformat()

        try:
            latest, _ = async_monitoring.snapshot(doc)
            if async_monitoring.owned(latest, generation)["state"] != "ready":
                deny("native wake listener stopped before submission")
            count("native_gate_checks")
            path, current_baseline = ready(lease, doc, latest["targets"])
            if current_baseline != baseline:
                deny("native turn changed before submission")

            def check_invocation(current):
                active = async_monitoring.owned(current, generation)
                gaps = recovery_targets(current)
                invalid = [
                    cursor["binding"]
                    for cursor in current.get("cursors", ())
                    if cursor.get("reported") in {"identity_changed", "exited"} or cursor.get("state")=="exited"
                ]
                batch = [
                    row
                    for row in current["events"]
                    if row.get("notification", {}).get("id") == notice_id
                ]
                if (
                    active["state"] != "ready"
                    or not batch
                    or observation.compact_gap_pending(current)
                    or any(
                        row["handling"] != "pending"
                        or row["observation"]["binding"] in gaps
                        or row["observation"]["binding"] in invalid
                        for row in batch
                    )
                ):
                    deny("native invocation was fenced before submission")
                return active, batch

            def gap_revision(current, batch):
                bindings = [row["observation"]["binding"] for row in batch]
                return [
                    row["id"]
                    for row in current["events"]
                    if row["observation"]["kind"] == "observation_gap"
                    and row["observation"]["binding"] in bindings
                ]

            admission_revision = []

            def admit_invocation(current):
                active, batch = check_invocation(current)
                admission_revision[:] = gap_revision(current, batch)
                for row in batch:
                    row["notification"]["phase"] = "admitted"
                if not attributable_route(lease):
                    active["wake"]["probe_consumed"] = True

            observation._change(doc, None, admit_invocation, guard=admit)
            # Neither storage nor a host probe holds the admission gate. If
            # revoked during either, the durable intent is known unsent.
            with fence[0] if fence else nullcontext():
                if fence and fence[1].is_set():
                    deny("listener revoked before native submission")
                current, _ = async_monitoring.snapshot(doc)
                _, batch = check_invocation(current)
                if fence and len(fence)>2 and any(
                    row["observation"]["binding"] in fence[2] for row in batch
                ):
                    deny("collector lost coverage before native submission")
                if gap_revision(current, batch) != admission_revision:
                    deny("target continuity changed before native submission")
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
            count("native_submissions")
            if lease["channel"] == "tui-queue" and recipient.get("app_server"):
                outcome = codex_queue.enqueue(path, recipient, message)
            else:
                outcome = transport(path, recipient, message)
        except codex_queue.QueueNotAttempted as error:
            rejected = isinstance(error, codex_queue.QueueUnavailable)
            reason = error.message if rejected else "pre_send_gate_closed"
            phase = "provider_rejected" if rejected else "revoked_before_call"
            observation._change(
                doc,
                None,
                lambda current: not_submitted(current, reason, phase),
                guard=guard,
            )
            return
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
    return "request_id" in outcome


def reconcile_direct(doc, holder, lease, lead):
    """Bind an Orca own-turn receipt to the unique matching native journal turn."""
    verify_grant(doc, holder, lease)
    record = lead["notification"]
    path = authenticate(lease, doc.root)
    request_id = record["transport"]["request_id"]
    evidence = adapter.wait_direct(path, lease["recipient"], request_id)
    if (evidence.get("status"), evidence.get("turn"), evidence.get("outcome")) != (
        "done",
        "own",
        "success",
    ):
        return False
    message = location(lease, lead["id"], record["id"])
    snapshot = orca.transcript(lease["recipient"], path)
    if snapshot.get("source") != "chat":
        return False
    offset = orca_claim.continuation_offset(snapshot, record["baseline"])
    if (
        sum(
            row.get("role") == "user" and row.get("text") == message
            for row in snapshot["entries"][offset:]
        )
        != 1
    ):
        return False
    matches = adapter.bound_journal(
        lease["native_journal"],
        after=record["baseline"]["native_turn"],
        message=message,
    )
    if (
        len(matches) != 1
        or not matches[0].get("completed")
        or not matches[0]["id"]
        or matches[0].get("first_input") != adapter.input_digest(message)
    ):
        return False
    turn = matches[0]["id"]
    value, _ = async_monitoring.snapshot(doc)
    bindings = {
        unified.digest(event["observation"]["binding"]): event["observation"]["binding"]
        for event in value["events"]
        if event.get("notification", {}).get("id") == record["id"]
        and notice_open(event)
    }
    with ExitStack() as locks:
        for key in sorted(bindings):
            locks.enter_context(observation.action_lock(doc, bindings[key]))

        def confirm(current):
            if (
                async_monitoring.owned(current, holder["generation"])["state"]
                != "ready"
            ):
                return
            for saved in current["events"]:
                notification = saved.get("notification", {})
                if notification.get("id") != record["id"] or not notice_open(saved):
                    continue
                if notification.get("turn") not in {None, turn}:
                    notification["transport_conflict"] = True
                    continue
                notification["native_wait"] = {
                    "status": "done",
                    "turn": "own",
                    "outcome": "success",
                }
                pending = notification.get("pending_action")
                if pending:
                    if pending.get("processing_revision") != processing_revision(saved):
                        notification["transport_conflict"] = True
                        notification["action_conflict"] = "event_changed_after_staging"
                        continue
                    try:
                        apply_action(
                            current,
                            saved,
                            notification,
                            pending["id"],
                            pending["action"],
                            pending["payload"],
                            pending["at"],
                            pending["monotonic_ns"],
                        )
                    except LbError:
                        notification["transport_conflict"] = True
                        continue
                    notification.pop("pending_action")
                notification["native_turn_proven"] = turn

        observation._change(
            doc,
            None,
            confirm,
            guard=lambda run: async_monitoring.require_scope(run, holder["scope"]),
        )
    return True


def read_notice(doc, lease, record):
    path = authenticate(lease, doc.root, same_caller=True)
    recipient = lease["recipient"]
    message = location(lease, record["lead"], record["id"])
    if lease["channel"] == "tui-queue":
        if recipient.get("app_server"):
            return read_tui_queue(path, lease, record, message)
        if lease.get("trusted_local") is True:
            return read_trusted_tui_notice(lease, record, message)
        active, _ = adapter.codex_journal(
            recipient["identity"]["session_id"], recipient["cwd"], recipient["home"]
        )
        if (
            not active
            or not active["id"]
            or hashlib.sha256(message.encode()).hexdigest() not in active["inputs"]
        ):
            deny("the original TUI turn has no matching native queue input")
        deny(
            "Codex queue does not expose the origin of this journal input; reconcile manually"
        )
    snapshot = orca.transcript(recipient, path)
    if snapshot["source"] != "chat":
        deny("the native Orca chat cannot be attributed")
    offset = orca_claim.continuation_offset(snapshot, record["baseline"])
    inputs = [row for row in snapshot["entries"][offset:] if row.get("role") == "user"]
    if (
        not inputs
        or snapshot["state"] != "working"
        or (
            inputs[-1]["text"] != message
            if lease["channel"] == "orca-chat"
            else message not in inputs[-1]["text"].splitlines()
        )
    ):
        deny("the original native chat turn has no matching notice input")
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
    journal = lease.get("native_journal")
    baseline = record.get("baseline", {}).get("native_turn")
    if not journal or not baseline:
        deny("original Orca notice has no pinned native Codex turn baseline")
    matches = adapter.bound_journal(journal, after=baseline, message=message)
    if (
        len(matches) != 1
        or not matches[0]["id"]
        or matches[0].get("completed") is not None
        or matches[0].get("first_input") != adapter.input_digest(message)
    ):
        deny("original Orca notice does not match one active Codex turn")
    return matches[0]["id"]


def read_trusted_tui_notice(lease, record, message):
    if (
        record.get("phase") != "admitted"
        or record.get("transport", {}).get("exit") != 0
    ):
        deny("original local TUI queue submission is unconfirmed")
    matches = adapter.bound_journal(
        lease["native_journal"], after=record["baseline"], message=message
    )
    if (
        len(matches) != 1
        or not matches[0]["id"]
        or matches[0].get("completed") is not None
        or matches[0].get("first_input_text_only") is not True
        or matches[0].get("first_input") != adapter.input_digest(message)
    ):
        deny("original notice does not match one active local TUI turn")
    return matches[0]["id"]


def read_tui_queue(path, lease, record, message):
    if record.get("phase") != "admitted":
        deny("original Codex queue submission was never admitted")
    transport = record.get("transport", {})
    client_digest = transport.get("client_id_sha256")
    if (
        transport.get("state") != "submitted"
        or not isinstance(transport.get("queue_id"), str)
        or not transport["queue_id"]
        or not isinstance(client_digest, str)
        or len(client_digest) != 64
    ):
        deny("original Codex queue receipt is unavailable")
    matches = adapter.bound_journal(
        lease["native_journal"], after=record["baseline"], message=message
    )
    if (
        len(matches) != 1
        or not matches[0]["id"]
        or matches[0].get("completed") is not None
        or matches[0].get("first_input") != adapter.input_digest(message)
        or matches[0].get("trigger") != "queue"
        or matches[0].get("client_id_sha256") != client_digest
    ):
        deny("original queue notice has no unique active Codex turn")
    turn = matches[0]["id"]
    codex_queue.verify_input(path, lease["recipient"], turn, client_digest, message)
    return turn


def apply_action(current, row, note, action_id, action, payload, at, monotonic_ns):
    previous = next(
        (saved for saved in row["history"] if saved["id"] == action_id), None
    )
    if previous is not None and previous.get("wake_attempt") != note["id"]:
        deny("action ID was already used outside this native notice")
    observation.event_transition(current, row["id"], action_id, action, payload)
    entry = next(saved for saved in row["history"] if saved["id"] == action_id)
    entry["wake_attempt"] = note["id"]
    note.setdefault(
        "first_action",
        {"id": action_id, "at": at or entry["at"], "monotonic_ns": monotonic_ns},
    )
    note["state"] = "handled"


def processing_revision(row):
    return unified.digest([row["handling"], row.get("conclusion"), row["history"]])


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
                    if lease.get("trusted_local") is True:
                        note["turn_evidence"] = "trusted_local_notice"
                selected.append(row)
            elif row["id"] == target_id:
                if lease["channel"] == "orca-chat" and not note.get(
                    "native_turn_proven"
                ):
                    pending = {"id": action_id, "action": action, "payload": payload}
                    if earlier := note.get("pending_action"):
                        if any(earlier[key] != item for key, item in pending.items()):
                            deny("another action is pending native request attribution")
                    else:
                        observation.event_transition(
                            deepcopy(current), target_id, action_id, action, payload
                        )
                        note["pending_action"] = pending | {
                            "at": utc().isoformat(),
                            "monotonic_ns": time.monotonic_ns(),
                            "processing_revision": processing_revision(row),
                        }
                else:
                    apply_action(
                        current,
                        row,
                        note,
                        action_id,
                        action,
                        payload,
                        None,
                        time.monotonic_ns(),
                    )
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
