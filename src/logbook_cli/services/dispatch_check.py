"""Read-only preparation. A seat observation is never a send permit."""

from logbook_cli import execution, lifecycle, task_identity
from logbook_cli.commands.common import query_gap, query_scope
from logbook_cli.document import EXIT_PATH, LbError
from logbook_cli.services import herdr_capacity, run_ownership, schedule, task_authority
from logbook_cli.services import task_coordination as coordination
from logbook_cli.services.common import query_route, query_snapshot, verify_query


def preparation(pending, blockers, seat, bound, monitored):
    if pending:
        return ["reconcile_original_operation"]
    if blockers:
        return list(dict.fromkeys(blockers))
    if seat != "reuse":
        return [
            "verify_binding"
            if bound
            else "prepare_seat"
            if seat == "new"
            else "verify_capacity"
        ]
    return ([] if monitored else ["configure_monitoring"]) + [
        "review_package",
        "refresh_schedule",
    ]


def capacity_gap(capacity, existing):
    if not capacity or capacity["unresolved"]:
        return "verify_capacity"
    if existing:
        return None if existing in capacity["occupied"] else "verify_binding"
    if capacity["remaining"] is None:
        return "verify_capacity"
    return "wait_for_capacity" if capacity["remaining"] <= 0 else None


def dispatch_check(root, log, *, task_id, live=False):
    snapshot = query_snapshot(
        root, log, with_execution=True, with_monitoring=True, load_dependencies=True
    )
    doc, run = snapshot.doc, snapshot.run
    try:
        task, _, _ = task_identity.lookup(doc, task_id)
    except LbError as exc:
        raise LbError("invalid_identity", EXIT_PATH) from exc
    route, evidence = query_route(snapshot)
    records = (run or {}).get("execution", {})
    runtime = records.get("tasks", {}).get(task_id, {})
    assignment = runtime.get("assignee")
    actor = (assignment or {}).get("subject_id")
    approval = schedule.grant(evidence, route, task_id, actor, "dispatch")
    binding = runtime.get("execution_bindings", {}).get(
        runtime.get("current_binding_id")
    )
    place = schedule.placement(runtime, approval, route)
    ops = records.get("operations", {})
    pending = [key for key, op in ops.items() if op["outcome"] == "unknown"]
    blockers = []
    if not run or doc.sync_status != "synced" or not evidence:
        blockers.append("verify_run_thinking_and_route")
    if (
        lifecycle.get(doc)["value"] != "active"
        or doc.preflight
        or task.human
        or task.effective_state not in {"pending", "active"}
    ):
        blockers.append("verify_task_state")
    if not assignment:
        blockers.append("confirm_assignment")
    if not approval:
        blockers.append("dispatch_authorization")
    if not place:
        blockers.append("verify_placement")
    if any(
        execution.operation_task(op) == task_id
        and op["outcome"] == "submitted"
        and op["request"].get("action") != "self-check"
        for op in ops.values()
    ):
        blockers.append("review_original_delivery")
    if not blockers and not pending:
        if live:
            try:
                run_ownership.require_coordinator(run)
                if task_authority.guidance_held(None) and task_authority.guidance_held(
                    task_authority.caller()
                ):
                    blockers.append("guidance_hold")
            except (LbError, OSError):
                blockers.append("coordinator")
        if not blockers:
            blockers.extend(
                schedule.admit(
                    snapshot, {"id": task_id}, task, runtime, actor, approval, live
                )
            )
    capacity = {}
    seat = None
    native = place[3] if place else None
    if live and place and not blockers and not pending:
        capacity = herdr_capacity.schedule_capacity(
            doc.root, {place[:2]}, set(), live=True
        ).get(place[:2], {})
        gap = capacity_gap(capacity, (place[1], native["pane_id"]) if native else None)
        if gap:
            blockers.append(gap)
        elif not native:
            seat = "new"
    checks = coordination.dispatch_launcher(
        binding, live=live and not pending and not blockers
    )
    if checks["match"] and checks["session"] == "idle":
        seat = "reuse"
    elif binding and not blockers and not pending:
        blockers.append("verify_session_and_launcher")
    monitor = snapshot.monitoring or {}
    monitored = bool(
        native and any(t["binding"] == native for t in monitor.get("targets", []))
    )
    steps = preparation(pending, blockers, seat, binding, monitored)
    gaps = [
        query_gap("unknown_delivery", op, owner="Captain", next_action=steps[0])
        for op in pending
    ]
    if not pending:
        gaps.extend(
            query_gap(code, task_id, owner="Captain", next_action=code)
            for code in blockers or steps[:1]
        )
    verify_query(snapshot, (route, evidence))
    return dict(
        scope=query_scope(doc, task_id=task_id, route_ref=route.get("route_ref")),
        decision=steps[0],
        sources=["execution", "monitoring", "route"],
        gaps=gaps,
        steps=steps,
        assignment=assignment,
        assignment_revision=runtime.get("assignment_revision"),
        coordinator_term=(run_ownership.view(records)["current"] or {}).get("term"),
        matching_seats=[dict(native, status=seat or "unverified")] if native else [],
        capacity={k: v for k, v in capacity.items() if k != "occupied"},
        binding=(binding or {}).get("id"),
        launcher_checks=checks,
        monitoring=dict(
            configured=monitored, listener=(monitor.get("listener") or {}).get("status")
        ),
        pending_operations=pending,
        text=f"{task_id}: {seat or 'unverified'} | " + " -> ".join(steps + pending),
    )
