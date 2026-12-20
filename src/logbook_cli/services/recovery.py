"""Read-only recovery from one Run and its bound observation journal."""

from collections import defaultdict

from logbook_cli import execution, execution_facts, lifecycle, unified, views
from logbook_cli.commands.common import query_gap, query_scope
from logbook_cli.services import readiness, task_coordination
from logbook_cli.services.common import query_route, query_snapshot, verify_query
from logbook_cli.services.route_evidence import active_records, current_records


def next_action(row):
    if any(op["outcome"] == "unknown" for op in row["operations"]):
        return "reconcile_original_operation"
    if any(a["status"] in {"submitted", "unknown"} for a in row["answers"]):
        return "reconcile_original_answer"
    if row["status"] in {"done", "cancelled", "not-applicable"}:
        return "review_history"
    if row["human"] or row["status"] in {"pause", "blocked"} or row["held"]:
        return "await_decision"
    if row["handoff"]["conflict"] or (
        row["handoff"]["release_id"] and not row["handoff"]["complete"]
    ):
        return "verify_ownership"
    kinds = {
        e["kind"] for e in row["events"] if e["current"] and e["handling"] != "resolved"
    }
    state = row["session"]
    if state == "identity_changed" or kinds & {
        "identity_changed",
        "observation_gap",
        "unavailable",
    }:
        return "verify_session"
    if kinds & {"settled", "needs_input"}:
        return "retrieve_and_verify"
    if "exited" in kinds or state == "exited":
        return "check_artifacts"
    if state == "working":
        return "resume_observation"
    if state == "blocked":
        return "retrieve_and_verify"
    if row["reconcile"]:
        return "reconcile_business_start"
    return "verify_session"


def monitor_records(monitor):
    for event in monitor.get("events", []):
        observation = event.get("observation", {})
        yield (
            "events",
            observation.get("binding"),
            {
                "id": event.get("id"),
                "kind": observation.get("kind"),
                "handling": event.get("handling"),
                "observed_at": observation.get("observed_at"),
            },
        )
    for answer in monitor.get("answers", []):
        yield (
            "answers",
            answer.get("binding"),
            {
                "id": answer.get("id"),
                "event_id": answer.get("event_id"),
                "status": answer.get("status"),
            },
        )


def attach_monitor(rows, monitor, unassigned):
    owners = defaultdict(list)
    for row in rows:
        for binding in row["bindings"]:
            owners[unified.digest(binding["native"])].append((row, binding))
    for kind, native, record in monitor_records(monitor):
        matches = owners[unified.digest(native)]
        if len(matches) != 1:
            unassigned[kind].append(record)
            continue
        row, binding = matches[0]
        row[kind].append(
            dict(record, binding_id=binding["id"], current=binding["current"])
        )
    return owners


def route_checks(row, route, evidence):
    key = row["id"]
    if not key or not route or not evidence:
        return ["verify_route", "verify_criteria", "verify_authorization"]

    def current(kind):
        return current_records(
            active_records(kind, evidence[kind]),
            key,
            route["route_ref"],
            route["task_scopes"].get(key),
        )

    checks = []
    confirmation = current("confirmations")
    if not confirmation or any(c.get("status") != "confirmed" for c in confirmation):
        checks.append("verify_route")
    observations = [o for o in current("observations") if o.get("task_id") == key]
    if not observations or any(
        o.get("criteria_digest") != row["criteria_digest"] for o in observations
    ):
        checks.append("verify_criteria")
    actor = (row["execution"]["assignee"] or {}).get("subject_id")
    grants = [
        g
        for g in active_records("grants", evidence["grants"])
        if g.get("task_id") == key
        and g.get("actor") == actor
        and g.get("action") == "dispatch"
    ]
    if (
        not actor
        or any(g.get("status") == "revoked" for g in grants)
        or not any(
            g.get("status") == "granted"
            for g in current_records(
                grants, key, route["route_ref"], route["task_scopes"].get(key)
            )
        )
    ):
        checks.append("verify_authorization")
    return checks


def task_evidence(row, projection, records):
    key = row["id"]
    runtime = records.get("tasks", {}).get(key, {})
    bindings = []
    for name, value in runtime.get("execution_bindings", {}).items():
        current = (
            name == runtime.get("current_binding_id")
            and value["subject"] == runtime.get("assignee")
            and value["assignment_revision"] == runtime.get("assignment_revision")
        )
        bindings.append(
            {
                "id": name,
                "native": task_coordination.native_binding(value),
                "current": current,
                "digest": unified.digest(value),
            }
        )
    ownership = execution_facts.project(records.get("facts", []), records, task_id=key)
    handoff = ownership["handoff"] or {}
    release = ownership["release"]
    # Do not expose free-form evidence, work directories or saved messages.
    projection = {k: projection[k] for k in ("assignee", "status", "start_status")}
    return dict(
        row,
        task_id=key,
        bindings=bindings,
        operations=[],
        events=[],
        answers=[],
        session="unknown",
        execution=projection,
        reconcile=bool(key and readiness.unresolved_operation(records, key)),
        handoff={
            "owner": ownership["reported_owner"],
            "release_id": release and release["id"],
            "complete": ownership["handoff_reported_complete"],
            "conflict": bool(
                ownership["takeover"] and ownership["reported_owner"] == "unknown"
            ),
            "evidence": {
                k: handoff.get(k, {}).get("status")
                for k in ("receipt", "execution_ready", "monitor_ready", "ownership")
            },
        },
    )


def recovery_data(snapshot, route, evidence, live):
    doc = snapshot.doc
    monitor = snapshot.monitoring or {}
    records = dict(snapshot.execution or {})
    ops = records.setdefault("operations", {})
    if isinstance(ops, list):
        records["operations"] = ops = {op["id"]: op for op in ops}
    tasks = views.query_tasks(doc)
    rows = [
        task_evidence(row, projection, records)
        for row, projection in zip(tasks, snapshot.execution_rows(tasks))
    ]
    by_id = {r["id"]: r for r in rows if r["id"]}
    unassigned = {"events": [], "answers": [], "operations": [], "bindings": []}
    for key, runtime in records.get("tasks", {}).items():
        if key not in by_id:
            unassigned["bindings"].extend(
                {"task_id": key, "id": i} for i in runtime.get("execution_bindings", {})
            )
    gaps = []
    for identity, op in ops.items():
        request = op["request"]
        key = execution.operation_task(op)
        target = by_id.get(key, unassigned)
        current = any(
            b["current"]
            and b["id"] == request.get("binding_id")
            and b["native"]["session_id"] == request.get("session_id")
            and b["digest"] == request.get("binding_digest")
            and request.get("run_id") == query_scope(doc)["run_id"]
            for b in target["bindings"]
            if "current" in b
        )
        target["operations"].append(
            {
                "id": identity,
                "task_id": key,
                "current": current,
                "binding_id": request.get("binding_id"),
                "outcome": op["outcome"],
                "dispatch_sequence": op.get("dispatch_sequence"),
                "action": request.get("action", "send"),
            }
        )
        if op["outcome"] == "unknown":
            gaps.append(
                query_gap(
                    "UNKNOWN_DELIVERY",
                    identity,
                    owner="Captain",
                    retry_safe=False,
                    clear_when="Verify original delivery in log execution context and the original session.",
                    next_action="reconcile_original_operation",
                )
            )
    owners = attach_monitor(rows, monitor, unassigned)
    for answer in monitor.get("answers", []):
        if answer.get("status") in {"unknown", "submitted"}:
            gaps.append(
                query_gap(
                    "ANSWER_UNRESOLVED",
                    answer.get("id"),
                    owner="Captain",
                    retry_safe=False,
                    clear_when="Check original answer with agent answer reconcile.",
                    next_action="reconcile_original_answer",
                )
            )
    listener = {
        "recorded": (monitor.get("listener") or {}).get("status"),
        "lock": task_coordination.listener_status(doc)
        if live and monitor
        else "unknown",
    }
    lifecycle_value = lifecycle.get(doc)["value"]
    for row in rows:
        row["listener"] = listener
        row["held"] = lifecycle_value in {"paused", "completed", "terminated"}
        row["recheck"] = route_checks(row, route, evidence)
        current_binding = next((b for b in row["bindings"] if b["current"]), None)
        if current_binding:
            native = current_binding["native"]
            configured = any(t["binding"] == native for t in monitor.get("targets", []))
            unique = len(owners[unified.digest(native)]) == 1
            if (
                live
                and unique
                and configured
                and not row["human"]
                and doc.sync_status == "synced"
            ):
                row["session"] = task_coordination.probe_session(native)
            elif not live and unique and configured:
                cursor = next(
                    (c for c in monitor.get("cursors", []) if c["binding"] == native),
                    {},
                )
                if cursor.get("observed"):
                    row["session"] = cursor.get("state", "unknown")
        row["session_source"] = (
            "unknown"
            if row["session"] == "unknown"
            else "live"
            if live
            else "historical"
        )
        row["next_action"] = next_action(row)
        if (
            row["identity_gap"]
            or row["next_action"] == "verify_session"
            or live
            and current_binding
            and row["session"] in {"unknown", "identity_changed"}
        ):
            gaps.append(
                query_gap(
                    row["identity_gap"] or "SESSION_UNVERIFIED",
                    row["id"] or row["locator"],
                    next_action="verify_session",
                )
            )
    for row in rows:
        row["dispatch_blocked"] = (
            True
            if row["reconcile"]
            else any(gap["code"] == "UNKNOWN_DELIVERY" for gap in gaps)
        )
    return rows, unassigned, listener, gaps


def recover_view(root, log, *, live=False):
    snapshot = query_snapshot(
        root, log, with_execution=True, with_monitoring=True, load_dependencies=True
    )
    route, evidence = query_route(snapshot)
    rows, unassigned, listener, gaps = recovery_data(snapshot, route, evidence, live)
    verify_query(snapshot, (route, evidence))
    history = (snapshot.execution or {}).get("coordinator_history", [])
    return dict(
        scope=query_scope(snapshot.doc, route_ref=route.get("route_ref")),
        coordinator_term=history[-1]["term"] if history else None,
        decision="review",
        sources=views.query_sources(snapshot.doc),
        gaps=gaps,
        tasks=rows,
        unassigned=unassigned,
        listener=listener,
        dispatch_blocked=any(g["code"] == "UNKNOWN_DELIVERY" for g in gaps),
        text="\n".join(
            [
                f"{r['id'] or r['locator']['line']}: {r['next_action']} ({r['session_source']})"
                for r in rows
            ]
            + [f"{g['object']}: {g['code']}" for g in gaps]
        )
        or "No tasks",
    )
