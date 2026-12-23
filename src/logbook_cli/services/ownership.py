"""Explain the current execution checkpoint without granting an operation."""

from logbook_cli import execution, execution_facts, task_identity, views
from logbook_cli.commands.common import query_gap, query_scope
from logbook_cli.document import EXIT_PATH, LbError
from logbook_cli.services import run_ownership, task_authority
from logbook_cli.services.common import query_snapshot


def explain(records, task_id, run_id):
    facts = records.get("facts", [])
    operations = records.get("operations", {})
    if isinstance(operations, list):
        operations = {op["id"]: op for op in operations}
    runtime = {**records, "operations": operations, "facts": facts}
    state = {
        **runtime,
        "captain": records.get("captain", "captain"),
        "operations": list(operations.values()),
    }
    projected = execution.projection(state, runtime, task_id=task_id)
    handoff = execution_facts.handoff_evidence(runtime, projected, run_id=run_id)
    release = projected["release"]
    if handoff["missing"] or projected["unresolved_operations"]:
        if projected["handoff_reported_complete"]:
            projected["reported_owner"] = "unknown"
        projected["handoff_reported_complete"] = False
    if projected["unresolved_operations"]:
        decision = "reconcile_original_operation"
    elif projected["handoff_reported_complete"]:
        decision = "handed_back"
    elif release:
        if release["scope"] == "task" and not handoff["operation_id"]:
            decision = "verify_original_send"
        elif handoff["missing"]:
            decision = "verify_handoff"
        else:
            decision = "record_consolidated_handoff"
    elif projected["takeover"]:
        decision = "retain_takeover"
    else:
        decision = "review_assignment"
    return projected, handoff, decision


def ownership(root, log, *, task_id):
    snapshot = query_snapshot(root, log, with_execution=True)
    doc = snapshot.doc
    try:
        task, _, _ = task_identity.lookup(doc, task_id)
    except LbError as exc:
        raise LbError("invalid_identity", EXIT_PATH) from exc
    records = snapshot.execution or {}
    scope = query_scope(doc, task_id=task_id)
    projected, handoff, decision = explain(records, task_id, scope["run_id"])
    role = task_authority.responsibility(
        task,
        records.get("tasks", {}).get(task_id, {}),
        projected,
        records.get("captain", "captain"),
    )
    coordinator = None
    if snapshot.run:
        view = run_ownership.view(records)
        current = view["current"] or {}
        native = current.get("coordinator", {})
        coordinator = {
            "status": view["status"],
            "term": current.get("term"),
            "session_id": native.get("session_id"),
            "runtime": native.get("runtime"),
        }
    gaps = [
        query_gap(
            "unknown_delivery",
            op,
            owner="Captain",
            next_action="reconcile_original_operation",
            clear_when="Reconcile the original send before transferring ownership.",
        )
        for op in projected["unresolved_operations"]
    ]
    gaps.extend(
        query_gap(
            "missing_evidence",
            name,
            owner="Captain",
            retry_safe=False,
            next_action="verify_handoff",
            clear_when="Verify a runtime observation for this release, send and binding.",
        )
        for name in handoff["missing"]
    )
    if decision == "record_consolidated_handoff":
        gaps.append(query_gap("incomplete_checkpoint", task_id, next_action=decision))
    if projected["takeover"] and projected["reported_owner"] == "unknown":
        gaps.append(
            query_gap("ownership_unverified", task_id, next_action="verify_ownership")
        )
    lines = [
        f"{task_id}: {decision} / responsibility: {role['executor'] or 'unknown'}",
        "Permission: verify with task execution-check",
    ]
    if handoff["missing"]:
        lines.append("Missing: " + ", ".join(handoff["missing"]))
    return dict(
        scope=scope,
        decision=decision,
        sources=views.query_sources(doc),
        gaps=gaps,
        **role,
        run_coordinator=coordinator,
        takeover=projected["takeover"],
        checkpoint=projected["ownership"],
        release=projected["release"],
        restricted=projected["restricted"],
        reported_owner=projected["reported_owner"],
        handoff_reported_complete=projected["handoff_reported_complete"],
        handoff=handoff,
        unresolved_operations=projected["unresolved_operations"],
        text="\n".join(lines),
    )
