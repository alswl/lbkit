"""Authenticated lease, notice journal and first-action evidence for native wake."""

import hashlib
import json
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from logbook_cli import observation, unified
from logbook_cli.adapters import herdr, orca
from logbook_cli.adapters import monitoring_wake as adapter
from logbook_cli.document import EXIT_REFUSED, EXIT_USAGE, LbError, safe_path
from logbook_cli.services import (
    agent_observation,
    async_monitoring,
    captain_handoff,
    orca_claim,
    orca_peer,
    run_ownership,
    task_authority,
)
from logbook_cli.services.common import load

CHANNELS = ("tui-queue", "orca-mail", "orca-chat")
NAMESPACE = "lbkit-monitoring-wake"


def utc():
    return datetime.now(timezone.utc)


def deny(message):
    raise LbError(message, EXIT_REFUSED)


def notice_open(event):
    return event.get("notification", {}).get("state") in {
        "unknown",
        "submitted",
        "read",
    }


def register(root, log, input_file, token):
    doc = load(root, log, load_dependencies=False)
    value, current = async_monitoring.snapshot(doc)
    if current != token or not value:
        deny("configure targets and reread monitoring context")
    if value.get("inbox", {}).get("state", "stopped") != "stopped" or any(
        notice_open(event) for event in value["events"]
    ):
        deny("stop the inbox and reconcile original wake notices before registering")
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
    adapter.isolation()
    authority = async_monitoring.scope(async_monitoring.run_scope(doc))
    if not authority["coordinator"]:
        deny("native wake requires a signed Run coordinator term")
    machine = run_ownership.machine_id()
    if machine != authority["coordinator"]["coordinator"]["machine_id"]:
        deny("native wake recipient is on another machine")
    peer = adapter.anchor("codex")
    if channel == "tui-queue":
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
        recipient = {"identity": identity, "cwd": str(Path.cwd()), "home": str(home)}
        active, _ = adapter.codex_journal(
            identity["session_id"], recipient["cwd"], home
        )
        if active is None or not active["id"]:
            deny("registration must originate during a native TUI turn")
        baseline = active["id"]
    else:
        exe = adapter.executable(orca.configured_executable(doc.root))
        recipient = payload["orca_binding"]
        try:
            orca.validate_binding(recipient)
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise LbError("invalid Orca native descriptor", EXIT_USAGE) from exc
        if recipient["runtime_locator"]["recipient"]["kind"] != "chat":
            deny("Orca native wake requires a structured chat")
        orca_peer.require_anchor(peer, recipient)
        orca.inspect(recipient, exe["path"])
        if orca.native_agent(recipient, exe["path"]) != "codex":
            deny("Orca registration requires a native Codex chat")
        transcript = orca.transcript(recipient, exe["path"])
        if transcript["state"] != "working":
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
        if value.get("inbox", {}).get("state", "stopped") != "stopped" or any(
            notice_open(event) for event in value["events"]
        ):
            deny("inbox or notice state changed")
        value["wake_registration"] = registration

    # Same listener fence as start. Registration cannot race a different
    # holder's detached worker or a foreground waiter.
    with observation.listener_lock(doc):
        _, version = observation._change(
            doc,
            token,
            save,
            guard=lambda run: async_monitoring.require_scope(run, authority),
        )
    return {
        "lease_id": lease_id,
        "final_assistant_marker": marker(registration),
        "signing_payload": signing_payload(registration).decode(),
        "version_token": version,
    }


def marker(registration):
    return "lb wake ready " + registration["id"]


def signing_payload(registration):
    return unified.encode(
        {
            "namespace": NAMESPACE,
            "authorization": "dedicated background account; no draft, remote input or competing editor",
            "registration": registration,
        }
    )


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


def ready(registration, doc, *, opening=False):
    adapter.isolation()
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
        native = herdr.invoke(
            "local",
            "agent",
            "get",
            identity["pane_id"],
            server=identity["server"],
            explicit_default=True,
            process_timeout=4,
        )
        if native.get("result", {}).get("agent", {}).get("agent_status") not in {
            "idle",
            "done",
        }:
            deny("TUI native idle state is unverified")
        if opening and (
            last["id"] != registration["baseline"]
            or last["final"] != marker(registration)
        ):
            deny("original TUI registration turn did not complete with the marker")
        return path, None
    snapshot = orca.transcript(recipient, path)
    if snapshot["state"] != "done":
        deny("Orca chat is busy or its completed turn is unverified")
    if opening:
        orca_claim.require_reply(
            snapshot,
            registration["baseline"],
            recipient["session_id"],
            marker(registration),
        )
    return path, orca_claim.prefix(snapshot)


def authorize(doc, value, channel, signature):
    registration = value.get("wake_registration")
    if (
        not registration
        or registration["channel"] != channel
        or not signature
        or registration["revision"] != value["revision"]
        or registration["build"] != async_monitoring.cli_identity().implementation
        or registration["authority"]
        != async_monitoring.scope(async_monitoring.run_scope(doc))
    ):
        deny("native delivery requires a fresh signed registration for this channel")
    signers = signers_digest()
    proof = task_authority.verify(
        doc, signature, signing_payload(registration), namespace=NAMESPACE
    )
    ready(registration, doc, opening=True)
    if signers_digest() != signers:
        deny("native wake authority changed while verifying the authorization")
    return {
        "registration": registration,
        "signature_sha256": proof,
        "signers_sha256": signers,
        "signature_file": safe_path(doc.root, signature)
        .relative_to(doc.root)
        .as_posix(),
    }


def signers_digest():
    return hashlib.sha256(
        captain_handoff.trusted_file(
            captain_handoff.authority() / captain_handoff.SIGNERS
        )
    ).hexdigest()


def verify_grant(doc, holder):
    grant = holder["wake"]
    lease = grant["registration"]
    if (
        lease["authority"] != holder["scope"]
        or lease["build"] != holder["build"]
        or lease["revision"] != holder["revision"]
        or grant["signers_sha256"] != signers_digest()
    ):
        deny("native wake authority changed")
    verified = task_authority.verify(
        doc, grant["signature_file"], signing_payload(lease), namespace=NAMESPACE
    )
    if verified != grant["signature_sha256"]:
        deny("native wake authorization signature changed")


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


def eligible_events(value):
    targets = [target["binding"] for target in value["targets"]]
    return [
        event
        for event in value["events"]
        if event["handling"] == "pending"
        and "notification" not in event
        and event["observation"].get("binding") in targets
        and event["observation"].get("source")
        in {
            "bound_receipt",
            "inbox_deadline",
            "herdr_subscription",
        }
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
    eligible[0]["notification"] = record
    for event in eligible[1:]:
        event["notification"] = {k: v for k, v in record.items() if k != "baseline"}
    return notice_id, message


def send(doc, generation):
    value, _ = async_monitoring.snapshot(doc)
    holder = async_monitoring.owned(value, generation)
    if holder["state"] != "ready" or not holder.get("wake"):
        return
    if any(notice_open(event) for event in value["events"]) or not eligible_events(
        value
    ):
        return
    lease = holder["wake"]["registration"]

    def guard(run):
        async_monitoring.require_scope(run, lease["authority"])

    with run_ownership.transport_fence(doc):
        run = async_monitoring.run_scope(doc)
        guard(run)
        permitted = {}
        for event in eligible_events(value):
            try:
                require_event_operation(run, event)
            except LbError:
                continue
            permitted[event["id"]] = event
        if not permitted:
            return
        try:
            verify_grant(doc, holder)
            path, baseline = ready(lease, doc)
        except (LbError, OSError, ValueError, KeyError) as error:
            reason = (
                error.message
                if isinstance(error, LbError)
                else "native wake evidence unavailable"
            )

            def blocked(value):
                current = async_monitoring.owned(value, generation)
                if current["state"] == "ready":
                    current["wake_blocked"] = reason

            observation._change(doc, None, blocked, guard=guard)
            return
        planned = []

        def intent(value):
            result = propose(value, generation, baseline, permitted)
            if result:
                value["inbox"].pop("wake_blocked", None)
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

        def not_submitted(value):
            for event in value["events"]:
                record = event.get("notification", {})
                if record.get("id") == notice_id and record["state"] == "unknown":
                    record.update(state="not_submitted", reason="pre_send_gate_closed")
            async_monitoring.owned(value, generation)["wake_blocked"] = (
                "pre_send_gate_closed"
            )

        try:
            adapter.isolation()
            if (
                holder["wake"]["signers_sha256"] != signers_digest()
                or async_monitoring.date(lease["expires_at"]) <= utc()
            ):
                deny("native wake authorization changed")
            latest, _ = async_monitoring.snapshot(doc)
            if async_monitoring.owned(latest, generation)["state"] != "ready":
                deny("native wake listener stopped before submission")
        except (OSError, LbError):
            observation._change(doc, None, not_submitted, guard=guard)
            return
        try:
            transport = {
                "tui-queue": adapter.queue,
                "orca-chat": adapter.direct,
                "orca-mail": lambda path, target, body: adapter.mail(
                    path, target, body, notice_id
                ),
            }[lease["channel"]]
            outcome = transport(path, recipient, message)
        except (OSError, subprocess.SubprocessError, LbError, ValueError, KeyError):
            return  # Durable unknown, no retry on lost or ambiguous outcome.

        def admitted(value):
            for event in value["events"]:
                record = event.get("notification", {})
                if record.get("id") == notice_id:
                    if record["state"] in {"read", "handled"}:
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
    offset = orca_claim.continuation_offset(snapshot, record["baseline"])
    inputs = [row for row in snapshot["entries"][offset:] if row["role"] == "user"]
    if (
        not inputs
        or snapshot["state"] != "working"
        or message not in inputs[-1]["text"].splitlines()
    ):
        deny("the original native chat turn has no matching notice input")
    return unified.digest(inputs[-1])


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
    lease = value.get("inbox", {}).get("wake", {}).get("registration")
    record = lead.get("notification", {}) if lead else {}
    if (
        not lease
        or record.get("state") in {"retired", "not_submitted"}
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
