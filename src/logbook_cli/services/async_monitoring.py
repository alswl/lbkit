"""Admission and lifecycle for a detached local monitoring inbox."""

import json
import os
import re
import select
import socket
import stat
import subprocess
import sys
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path

from logbook_cli import observation, unified
from logbook_cli.adapters import watch
from logbook_cli.bootstrap import cli_identity
from logbook_cli.document import EXIT_ISSUES, EXIT_REFUSED, EXIT_USAGE, LbError
from logbook_cli.services import run_ownership
from logbook_cli.services.common import Result, load

CONTROL_TIMEOUT = 16


def validate_record(holder):
    required = {
        "generation",
        "epoch",
        "revision",
        "recovery_from",
        "state",
        "reason",
        "owner",
        "scope",
        "build",
        "deadline_at",
        "endpoint",
        "established",
    }
    if (
        not isinstance(holder, dict)
        or not required
        <= set(holder)
        <= required
        | {"wake", "wake_blocked", "watch_policy", "watch_modes", "failed_targets"}
        or any(
            type(holder[key]) is not int for key in ("generation", "epoch", "revision")
        )
        or not 0 < holder["epoch"] <= holder["generation"]
        or holder["revision"] < 0
        or holder["state"] not in ("starting", "ready", "stopping", "stopped", "failed")
        or not isinstance(holder["reason"], str)
        or type(holder["established"]) is not bool
        or not isinstance(holder["build"], str)
        or not re.fullmatch(r"[0-9a-f]{64}", holder["build"])
        or (
            holder["recovery_from"] is not None
            and (
                type(holder["recovery_from"]) is not int
                or not 0 < holder["recovery_from"] < holder["generation"]
            )
        )
        or not isinstance(holder["scope"], dict)
        or set(holder["scope"]) != {"run_id", "coordinator"}
        or not isinstance(holder["scope"]["run_id"], str)
        or (
            holder["endpoint"] is not None
            and (
                not isinstance(holder["endpoint"], str)
                or not Path(holder["endpoint"]).is_absolute()
            )
        )
        or (
            holder["state"] == "ready"
            and (not holder["endpoint"] or not holder["established"])
        )
    ):
        raise ValueError("invalid asynchronous inbox record")
    if "watch_modes" in holder and (
        "watch_policy" not in holder
        or not isinstance(holder["watch_modes"], list)
        or any(
            mode not in ("subscribe", "wait", "poll") for mode in holder["watch_modes"]
        )
    ):
        raise ValueError("invalid watch modes")
    if (
        "watch_policy" in holder
        and watch.policy(holder["watch_policy"]) != holder["watch_policy"]
    ):
        raise ValueError("invalid persisted watch policy")
    if "failed_targets" in holder:
        failed = holder["failed_targets"]
        if (
            not isinstance(failed, list)
            or not failed
            or any(
                type(i) is not int or not 0 <= i < len(holder.get("watch_modes", []))
                for i in failed
            )
            or len(failed) != len(set(failed))
        ):
            raise ValueError("invalid failed target indexes")
    run_ownership.validate_identity(holder["owner"])
    if holder["deadline_at"] is not None:
        try:
            date(holder["deadline_at"])
        except LbError as exc:
            raise ValueError("invalid asynchronous inbox deadline") from exc


def snapshot(doc):
    if not doc.markdown_authority:
        raise LbError("async monitoring requires a managed Run", EXIT_REFUSED)
    value, version = observation.read(doc)
    return value or {}, version


def date(value):
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is None:
            raise ValueError
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError) as exc:
        raise LbError(
            "deadline or event time must be a timezone-aware timestamp", EXIT_USAGE
        ) from exc


def run_scope(doc):
    return unified.locate(doc.root, doc.path, required=True)[1]


def scope(run):
    return {
        "run_id": run["identity"]["run_id"],
        "coordinator": run_ownership.view(run["execution"])["current"],
    }


def require_scope(run, expected):
    if scope(run) != expected:
        raise LbError("Run or coordinator term changed", EXIT_REFUSED)


def owned(value, generation):
    holder = value.get("inbox", {})
    if holder.get("generation") != generation:
        raise LbError("monitoring listener generation changed", EXIT_REFUSED)
    return holder


def control(holder, command, timeout=CONTROL_TIMEOUT):
    return control_reply(holder, command, timeout, limit=32) == b"ok\n"


def control_reply(holder, command, timeout, *, limit):
    endpoint = holder.get("endpoint")
    if not endpoint:
        return None
    path = Path(endpoint)
    try:
        directory = path.parent.lstat()
        info = path.lstat()
        if (
            not (
                path.name == "control"
                and path.parent.name.startswith("lb-inbox-")
                or path.name == "s"
                and path.parent.name.startswith(".w-")
            )
            or not stat.S_ISDIR(directory.st_mode)
            or directory.st_uid != os.getuid()
            or directory.st_mode & 0o077
            or not stat.S_ISSOCK(info.st_mode)
            or info.st_uid != os.getuid()
        ):
            return None
        with socket.socket(socket.AF_UNIX) as channel:
            channel.settimeout(timeout)
            channel.connect(str(path))
            channel.sendall(command + b"\n")
            with channel.makefile("rb") as response:
                return response.readline(limit)
    except OSError:
        return None


def recovery_blockers(value):
    """Per-binding gaps and uncertain native delivery survive listener generations."""
    bindings = [target["binding"] for target in value.get("targets", [])]
    return [
        event
        for event in value.get("events", [])
        if (
            event.get("notification", {}).get("state")
            in {"unknown", "submitted", "read"}
            or (
                event.get("notification", {}).get("transport_conflict")
                and not event["notification"].get("reconciliation")
            )
            or event["handling"] != "resolved"
            and event.get("observation", {}).get("binding") in bindings
            and event["observation"].get("source") == "herdr_subscription"
            and event["observation"].get("kind") == "observation_gap"
        )
    ]


def subscribed_generation(value, holder):
    """Identify the last usable subscription in this activation."""
    if "last_subscribed_generation" in value:
        return value["last_subscribed_generation"]
    if not holder["established"]:
        return None
    if holder["state"] == "ready":
        return holder["generation"]
    return holder["recovery_from"] or holder["generation"]


def legacy_stop_tail(value, holder):
    return (
        "last_subscribed_generation" not in value
        and holder["established"]
        and holder["state"] == "stopping"
        and holder["recovery_from"] is not None
    )


def stop_blockers(value):
    return [
        event["notification"]
        for event in value.get("events", [])
        if event.get("notification", {}).get("sender", {}).get("cleanup")
        not in {None, "absent"}
    ]


def report(value, version, *, reason=None, code=0, running=None, require_ready=False):
    holder = value.get("inbox", {})
    listener = value.get("listener")
    state = holder.get("state", "stopped")
    if running is False and state == "ready":
        state, reason = "recovery_required", reason or "listener_unreachable"
    inbox_state = "unreachable" if running is False else holder.get("state", "stopped")
    blockers = recovery_blockers(value)
    sender_pending = stop_blockers(value)
    compact_gap = observation.compact_gap_pending(value)
    if state == "ready" and holder.get("failed_targets"):
        state, reason = (
            "recovery_required",
            reason
            or (
                "stop_and_reconfigure_terminal_targets"
                if any(
                    c.get("reported") in {"identity_changed", "exited"}
                    or c.get("state") == "exited"
                    for c in value.get("cursors", [])
                )
                else "target_collection_failed"
            ),
        )
    if state == "ready" and (blockers or sender_pending or compact_gap):
        state, reason = (
            "recovery_required",
            reason
            or (
                "sender_cleanup_unverified"
                if sender_pending
                else "legacy_capacity_reconciliation_required"
                if compact_gap
                else "original_evidence_unresolved"
            ),
        )
    reason = reason or holder.get("reason", "not_started")
    if require_ready and state == "recovery_required" and not code:
        code = EXIT_REFUSED
    grant = holder.get("wake", {})
    notification = grant.get("channel") or (grant.get("registration") or {}).get(
        "channel", "manual"
    )
    blocked = holder.get("wake_blocked")
    if grant and not blocked:
        if not grant.get("registration") and not grant.get("candidates"):
            blocked = "awaiting_original_registration"
        elif not grant.get("verified"):
            blocked = "awaiting_completed_registration_turn"
    registration = grant.get("registration")
    if registration and date(registration["expires_at"]) <= datetime.now(timezone.utc):
        blocked = "native_lease_expired"
    channel_state = "manual"
    if grant:
        channel_state = "armed"
        if inbox_state != "ready":
            channel_state = "inactive"
        elif blockers or sender_pending or compact_gap:
            channel_state = "recovery_required"
        elif grant.get("verified") and not blocked:
            submission_gap = {
                "orca-mail": "orca_mail_turn_provenance_unavailable",
                "tui-queue": None
                if (registration or {}).get("trusted_local") is True
                or (registration or {}).get("recipient", {}).get("app_server")
                else "codex_queue_turn_provenance_unavailable",
            }.get(notification)
            channel_state = "submission_only" if submission_gap else "ready"
            blocked = submission_gap
        elif grant.get("verified"):
            channel_state = "blocked"
    if state == "ready" and channel_state in {"armed", "blocked", "submission_only"}:
        state = "armed"
        if reason != "native_recheck_requested":
            reason = blocked or "native_channel_armed"
    if require_ready and state == "armed" and not code:
        code = EXIT_REFUSED
    if reason == "native_recheck_requested" and state in {"ready", "armed"}:
        state = channel_state = "recheck_pending"
    gaps = {"herdr_subscription": ["native_replay"]}
    if notification != "tui-queue":
        gaps["native_tui_queue"] = ["no_active_isolated_lease"]
    elif not (registration or {}).get("recipient", {}).get("app_server"):
        gaps["native_tui_queue"] = ["queue_to_turn_provenance", "atomic_input_gate"]
    else:
        gaps["native_tui_queue"] = [
            "automatic_queue_item_to_turn_id",
            "atomic_input_gate",
        ]
    if notification not in {"orca-mail", "orca-chat"}:
        gaps["native_orca_chat"] = ["no_active_isolated_lease"]
    elif notification == "orca-mail":
        gaps["native_orca_chat"] = ["mail_to_turn_provenance"]
    return Result(
        {
            "state": state,
            "reason": reason,
            "generation": holder.get("generation"),
            "implementation": holder.get("build"),
            "capability": "durable_inbox" if holder else None,
            "notification": notification,
            "inbox_state": inbox_state,
            "channel_state": channel_state,
            "channel_scope": "dedicated_local_workspace" if grant else "manual",
            "notification_blocked": blocked,
            "recovery_event_ids": [event["id"] for event in blockers],
            "sender_cleanup_pending": len(sender_pending),
            "channel_checked_at": grant.get("checked_at"),
            "submission_probe": bool(grant.get("submission_probe")),
            "submission_probe_consumed": bool(grant.get("probe_consumed")),
            "saturated_exit": value.get("saturated_exit"),
            "saturated_exit_sha256": unified.digest(value["saturated_exit"])
            if value.get("saturated_exit")
            else None,
            "saturated_exit_reconciliation": value.get("saturated_exit_reconciliation"),
            "unconfirmed_receipt_count": sum(
                event["handling"] != "resolved"
                and event.get("attribution") in {"pending", "disputed"}
                for event in value.get("events", [])
            ),
            "capability_gaps": gaps,
            "unresolved_event_count": sum(
                event["handling"] != "resolved" for event in value.get("events", [])
            ),
            "unknown_delivery_count": sum(
                e.get("notification", {}).get("state") in {"unknown", "submitted"}
                for e in value.get("events", [])
            ),
            "pending_answer_count": sum(
                answer["status"] in {"unknown", "submitted"}
                for answer in value.get("answers", [])
            ),
            "foreground_listener_recorded": (
                isinstance(listener, dict) and listener.get("status") == "active"
            ),
            "deadline_at": holder.get("deadline_at"),
            "version_token": version,
        },
        code=code,
        text=f"Post-turn monitoring: {state} ({reason}); notification: {notification}\n",
    )


def status(root, log, measure=False):
    doc = load(root, log, load_dependencies=False)
    value, version = snapshot(doc)
    holder = value.get("inbox", {})
    if holder.get("state") == "ready" and holder["scope"] != scope(run_scope(doc)):
        if measure:
            return Result({"reason": "measurement_unavailable"}, EXIT_REFUSED)
        return report(value, version, reason="coordinator_changed", running=False)
    if measure:
        from logbook_cli.services.monitoring_inbox import WORK_COUNTERS

        raw = (
            control_reply(holder, b"measure", 0.5, limit=1024 * 1024)
            if holder.get("state") == "ready"
            else None
        )
        extended = "watch_policy" in holder
        try:
            evidence = json.loads(raw) if raw else None
            if (
                not isinstance(evidence, dict)
                or set(evidence)
                != {
                    "schema",
                    "generation",
                    "monotonic_ns",
                    "periodic_sampling",
                    "counters",
                }
                | ({"targets"} if extended else set())
                or evidence.get("generation") != holder.get("generation")
                or evidence.get("schema") != 1
                or type(evidence.get("monotonic_ns")) is not int
                or evidence.get("periodic_sampling")
                is not any(
                    row["mode"] == "poll"
                    for row in holder.get("watch_policy", {})
                    .get("targets", {})
                    .values()
                )
                or extended
                and (
                    not isinstance(evidence["targets"], list)
                    or len(evidence["targets"]) != len(value["targets"])
                )
                or not isinstance(evidence.get("counters"), dict)
                or set(evidence["counters"]) != set(WORK_COUNTERS)
                or any(
                    type(count) is not int or count < 0
                    for count in evidence["counters"].values()
                )
            ):
                raise ValueError
        except ValueError:
            return Result({"reason": "measurement_unavailable"}, EXIT_REFUSED)
        return Result({"measurements": evidence})
    running = (
        control(holder, b"status", timeout=0.5)
        if holder.get("state") == "ready"
        else None
    )
    return report(value, version, running=running)


def spawn(doc, generation, lock_fd):
    package_root = str(Path(__file__).resolve().parents[2])
    entry = (
        "import sys; sys.path.insert(0, sys.argv.pop(1)); "
        "from logbook_cli.services.monitoring_inbox import main; main(*sys.argv[1:])"
    )
    process = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            entry,
            package_root,
            str(doc.root),
            str(doc.path),
            str(generation),
            str(lock_fd),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        pass_fds=(lock_fd,),
        start_new_session=True,
    )
    assert process.stdout is not None
    ready = False
    try:
        with process.stdout:
            if select.select([process.stdout], [], [], CONTROL_TIMEOUT)[0]:
                ready = os.read(process.stdout.fileno(), 64) == b"ready\n"
        return ready
    finally:
        if not ready and process.poll() is None:
            with suppress(ProcessLookupError):
                process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    process.kill()
                process.wait(timeout=2)


def start_child(
    doc,
    value,
    version,
    action,
    deadline_at,
    identity,
    authority,
    wake=None,
    collection=None,
):
    old = value.get("inbox", {})
    resume = action == "resume"
    if resume and old.get("revision") != value["revision"]:
        return report(value, version, reason="targets_changed", code=EXIT_REFUSED)
    if any(
        item["binding"]["machine"] != "local"
        or item["binding"]["server"] != identity["server"]
        for item in value["targets"]
    ):
        return report(
            value, version, reason="local_server_scope_required", code=EXIT_REFUSED
        )
    generation = old.get("generation", 0) + 1
    interrupted = None
    if resume:
        previous = subscribed_generation(value, old)
        if type(previous) is int and old["epoch"] <= previous <= old["generation"]:
            interrupted = previous
    record = {
        "generation": generation,
        "epoch": old["epoch"] if resume else generation,
        "recovery_from": interrupted,
        "revision": value["revision"],
        "state": "starting",
        "reason": "listener_starting",
        "owner": identity,
        "scope": authority,
        "build": cli_identity().implementation,
        "deadline_at": old.get("deadline_at") if resume else deadline_at,
        "endpoint": None,
        "established": resume and old["established"],
    }
    if resume:
        collection = old.get("watch_policy")
        if "watch_modes" in old:
            record["watch_modes"] = old["watch_modes"]
    if collection is not None:
        record["watch_policy"] = collection
    if resume and old.get("wake"):
        wake = old["wake"].copy()
    if wake is not None:
        record["wake"] = wake

    def adopt(current):
        if not resume:
            current["last_subscribed_generation"] = None
        else:
            current.setdefault("last_subscribed_generation", interrupted)
            if old["established"] and interrupted == old["generation"]:
                from logbook_cli.services.monitoring_inbox import mark_gap

                mark_gap(current, interrupted)
        current["inbox"] = record

    try:
        with observation.listener_lock(doc, create=True) as lock_fd:
            if lock_fd is None:
                raise LbError("monitoring listener lock unavailable", EXIT_REFUSED)
            observation._change(
                doc,
                version,
                adopt,
                new_work=True,
                guard=lambda run: require_scope(run, authority),
            )
            try:
                ready = spawn(doc, generation, lock_fd)
            except OSError:
                ready = False
            if not ready:

                def failed(current):
                    holder = owned(current, generation)
                    if holder["state"] not in {"stopped", "failed"}:
                        holder.update(
                            state="failed", reason="listener_not_ready", endpoint=None
                        )

                observation._change(doc, None, failed)
    except LbError as exc:
        if str(exc.message).startswith("listener_busy:"):
            return report(value, version, reason="listener_busy", code=EXIT_REFUSED)
        raise
    value, version = snapshot(doc)
    holder = value["inbox"]
    refused = holder["reason"].startswith("wait_unavailable:") or holder["reason"] in {
        "coordinator_identity_unverified",
        "target_identity_unverified",
        "workspace_lock_unavailable",
    }
    return report(
        value,
        version,
        code=0
        if ready and holder["state"] == "ready"
        else EXIT_REFUSED
        if refused
        else EXIT_ISSUES,
        require_ready=True,
    )


def listener_released(doc):
    try:
        with observation.listener_lock(doc) as fd:
            return fd is not None
    except LbError as exc:
        if str(exc.message).startswith("listener_busy:"):
            return False
        raise


def stop(doc, value, version, authority):
    from logbook_cli.services.monitoring_inbox import finish_lifecycle, record_due

    holder = value.get("inbox", {})
    if not holder:
        return report(value, version, reason="already_stopped")
    if holder["state"] == "stopped":
        try:
            with observation.listener_lock(doc) as fd:
                if fd is None and holder["established"]:
                    return report(
                        value,
                        version,
                        reason="listener_lock_unverified",
                        code=EXIT_REFUSED,
                    )
                if any(
                    {"native_position", "native_completion"} & cursor.keys()
                    for cursor in observation.stored_cursors(value)
                ):
                    value, version = observation._change(
                        doc,
                        version,
                        lambda _: None,
                        guard=lambda run: require_scope(run, authority),
                    )
                return report(value, version, reason="already_stopped")
        except LbError as exc:
            if str(exc.message).startswith("listener_busy:"):
                return report(
                    value, version, reason="listener_lock_held", code=EXIT_REFUSED
                )
            raise

    def transition(current, *, ended):
        active = owned(current, holder["generation"])
        ended = ended and not stop_blockers(current)
        if ended:
            finish_lifecycle(
                current,
                active,
                state="stopped",
                reason="cancelled",
                gap=subscribed_generation(current, active) == active["generation"],
            )
            return
        if active["established"]:
            record_due(current, active, datetime.now(timezone.utc))
        active.update(state="stopping", reason="stop_requested")

    def guard(run):
        require_scope(run, authority)

    try:
        with run_ownership.transport_fence(doc, changing_owner=True):
            from logbook_cli.services.monitoring_wake import reconcile_senders

            if stop_blockers(value):
                value, version = reconcile_senders(doc, value, version, guard)
            try:
                with observation.listener_lock(doc) as fd:
                    if fd is None and holder["established"]:
                        return report(
                            value,
                            version,
                            reason="listener_lock_unverified",
                            code=EXIT_REFUSED,
                        )
                    value, version = observation._change(
                        doc,
                        version,
                        lambda current: transition(current, ended=True),
                        guard=guard,
                        terminal=True,
                    )
                    return report(
                        value,
                        version,
                        code=EXIT_REFUSED if stop_blockers(value) else 0,
                    )
            except LbError as exc:
                if not str(exc.message).startswith("listener_busy:"):
                    raise
            value, version = observation._change(
                doc,
                version,
                lambda current: transition(current, ended=False),
                guard=guard,
            )
    except run_ownership.TransportInFlight:
        value, version = snapshot(doc)
        return report(value, version, reason="transport_in_flight", code=EXIT_REFUSED)
    confirmed = control(value["inbox"], b"stop")
    value, version = snapshot(doc)
    empty = (
        confirmed and value["inbox"]["state"] == "stopped" and listener_released(doc)
    )
    return report(
        value,
        version,
        code=0 if empty else EXIT_REFUSED,
    )


def reconcile_capacity(root, log, generation, input_file, token):
    """Acknowledge the original compact gap without removing its evidence."""
    from logbook_cli.services.agent_observation import _input, validate_event_action

    doc = load(root, log, load_dependencies=False)
    run_ownership.require_document_coordinator(doc)
    run = run_scope(doc)
    run_ownership.require_coordinator(run)
    authority = scope(run)
    if authority["coordinator"] is None:
        raise LbError(
            "compact gap reconciliation requires a signed Run coordinator", EXIT_REFUSED
        )
    payload = _input(doc, input_file)
    if not isinstance(payload, dict) or set(payload) != {
        "exit_sha256",
        "assessment",
        "evidence",
    }:
        raise LbError(
            "capacity reconciliation requires exit_sha256, assessment and evidence",
            EXIT_USAGE,
        )
    validate_event_action(
        {key: payload[key] for key in ("assessment", "evidence")}, "capacity", "resolve"
    )
    if (
        not isinstance(payload["exit_sha256"], str)
        or not re.fullmatch(r"[0-9a-f]{64}", payload["exit_sha256"])
        or not payload["evidence"]
        or len(observation.encode(payload)) > 4096
    ):
        raise LbError(
            "capacity reconciliation requires bounded evidence and an exact digest",
            EXIT_USAGE,
        )

    def reconcile(value):
        compact = value.get("saturated_exit", {})
        if (
            value.get("inbox", {}).get("state") != "stopped"
            or compact.get("generation") != generation
            or not compact.get("gap")
            or unified.digest(compact) != payload["exit_sha256"]
        ):
            raise LbError(
                "stop the inbox and match the original compact gap", EXIT_REFUSED
            )
        previous = value.get("saturated_exit_reconciliation")
        if previous is not None:
            if any(previous.get(k) != v for k, v in payload.items()):
                raise LbError(
                    "compact gap reconciliation already recorded", EXIT_REFUSED
                )
            return
        value["saturated_exit_reconciliation"] = payload | {
            "generation": generation,
            "scope": authority,
            "at": datetime.now(timezone.utc).isoformat(),
        }

    def guard(current):
        require_scope(current, authority)
        run_ownership.require_coordinator(current)

    with run_ownership.transport_fence(doc, changing_owner=True):
        with observation.listener_lock(doc) as lock_fd:
            if lock_fd is None:
                raise LbError(
                    "compact gap requires a verified released listener lock",
                    EXIT_REFUSED,
                )
            try:
                value, version = observation._change(
                    doc, token, reconcile, guard=guard, terminal=True
                )
            except LbError as error:
                if not error.message.startswith("capacity_exceeded:"):
                    raise
                raise LbError(
                    "capacity_exceeded: retain the original Run and evidence; "
                    "use a separately authorized successor for new monitoring",
                    EXIT_REFUSED,
                ) from error
    return report(value, version, reason="legacy_capacity_reconciled")


def lifecycle(
    root,
    log,
    token,
    action,
    delivery=None,
    deadline_at=None,
    recipient_file=None,
    submission_probe=False,
    watch_policy=None,
):
    if submission_probe and delivery not in {"tui-queue", "orca-mail"}:
        raise LbError("--submission-probe requires tui-queue or orca-mail", EXIT_USAGE)
    if deadline_at is not None:
        if delivery is None:
            raise LbError("--deadline-at requires explicit --delivery", EXIT_USAGE)
        deadline_at = date(deadline_at).isoformat()
    doc = load(root, log, load_dependencies=False)
    value, version = snapshot(doc)
    if token != version:
        return report(value, version, reason="version_conflict", code=EXIT_REFUSED)

    collection = (
        watch.load_policy(doc, watch_policy, value.get("targets", []))
        if watch_policy is not None
        else None
    )

    # Keep the legacy no-effect stop available. Real ownership changes
    # below require a positively verified native coordinator.
    run_ownership.require_document_coordinator(doc)
    value, version = snapshot(doc)
    if token != version:
        return report(value, version, reason="version_conflict", code=EXIT_REFUSED)
    holder = value.get("inbox", {})
    if action == "stop" and not holder:
        return report(value, version, reason="already_stopped")
    if action != "stop" and not value.get("targets"):
        return report(value, version, reason="no_targets", code=EXIT_REFUSED)
    if action == "start" and delivery is None:
        return report(
            value, version, reason="capability_unavailable", code=EXIT_REFUSED
        )
    if action == "resume" and holder.get("state", "stopped") == "stopped":
        return report(value, version, reason="not_started", code=EXIT_REFUSED)

    identity = run_ownership.caller()
    authority = scope(run_scope(doc))
    if authority["coordinator"] and authority["coordinator"]["coordinator"] != identity:
        return report(value, version, reason="coordinator_changed", code=EXIT_REFUSED)
    if holder and (holder["owner"] != identity or holder["scope"] != authority):
        allow_stop = action == "stop" and authority["coordinator"] is not None
        if not allow_stop and (holder["state"] != "stopped" or action != "start"):
            return report(
                value, version, reason="coordinator_changed", code=EXIT_REFUSED
            )
    if action == "stop":
        return stop(doc, value, version, authority)
    if (
        holder.get("state", "stopped") != "stopped"
        and holder["build"] != cli_identity().implementation
    ):
        return report(value, version, reason="build_mismatch", code=EXIT_REFUSED)
    grant = holder.get("wake", {})
    current_mode = grant.get("channel") or (grant.get("registration") or {}).get(
        "channel", "inbox"
    )
    if (
        action == "start"
        and holder.get("state") == "ready"
        and (
            holder.get("deadline_at") != deadline_at
            or holder.get("watch_policy") != collection
            or current_mode != delivery
            or bool(grant.get("submission_probe")) != submission_probe
        )
    ):
        return report(value, version, reason="configuration_changed", code=EXIT_REFUSED)
    if (
        action == "start"
        and holder.get("state") == "ready"
        and recipient_file is not None
    ):
        from logbook_cli.services.agent_observation import _input

        if grant.get("recipient") != _input(doc, recipient_file):
            return report(
                value, version, reason="configuration_changed", code=EXIT_REFUSED
            )
    if holder.get("state") == "ready" and control(holder, b"status", timeout=0.5):
        latest, current = snapshot(doc)
        if current != version:
            return report(latest, current, reason="version_conflict", code=EXIT_REFUSED)
        status = report(latest, current, require_ready=True)
        if (
            not holder.get("wake")
            and status.value["state"] == "ready"
            and not status.value["unresolved_event_count"]
            and not status.value["pending_answer_count"]
        ):
            return report(latest, current, reason="listener_already_ready")
        if action == "resume" or holder.get("wake"):
            if stop_blockers(latest):
                from logbook_cli.services.monitoring_wake import reconcile_senders

                try:
                    with run_ownership.transport_fence(doc, changing_owner=True):
                        latest, current = reconcile_senders(
                            doc,
                            latest,
                            current,
                            lambda run: require_scope(run, authority),
                        )
                except run_ownership.TransportInFlight:
                    return report(
                        latest, current, reason="transport_in_flight", code=EXIT_REFUSED
                    )
            if not control(holder, b"resume", timeout=0.5):
                return report(latest, current, running=False, code=EXIT_REFUSED)
            latest, current = snapshot(doc)
            if holder.get("wake"):
                return report(
                    latest,
                    current,
                    reason="native_recheck_requested",
                    code=EXIT_REFUSED,
                )
        return report(latest, current, require_ready=True)
    if action == "start" and holder.get("state", "stopped") != "stopped":
        return report(
            value, version, reason="resume_required", code=EXIT_REFUSED, running=False
        )
    if holder.get("state") == "stopping":
        return report(value, version, reason="stop_in_progress", code=EXIT_REFUSED)
    wake = None
    if action == "start" and delivery != "inbox":
        from logbook_cli.services import monitoring_wake

        wake = monitoring_wake.authorize(doc, value, delivery, recipient_file)
        if submission_probe:
            if delivery == "tui-queue" and monitoring_wake.attributable_route(
                wake["registration"]
            ):
                raise LbError(
                    "--submission-probe requires a submission-only TUI registration",
                    EXIT_USAGE,
                )
            wake["submission_probe"] = True
    elif recipient_file is not None:
        raise LbError("--recipient-file requires an explicit Orca channel", EXIT_USAGE)
    return start_child(
        doc,
        value,
        version,
        action,
        deadline_at,
        identity,
        authority,
        wake=wake,
        collection=collection,
    )
