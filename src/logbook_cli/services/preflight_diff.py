"""Compare scoped readiness evidence without submitting or collecting checks."""

from datetime import datetime, timezone

from logbook_cli import execution, lifecycle, task_identity, views
from logbook_cli.commands.common import query_gap, query_scope
from logbook_cli.document import EXIT_PATH, EXIT_USAGE, LbError
from logbook_cli.services import preflight_plan, readiness
from logbook_cli.services.common import query_route, query_snapshot, verify_query
from logbook_cli.services.route_evidence import current_records


def attribution(row):
    return {
        k: row[k]
        for k in (
            "id",
            "supersedes",
            "task_id",
            "scope",
            "action",
            "object",
            "source",
            "owner",
            "actor",
            "subject_id",
            "candidate_ref",
            "route_ref",
            "observed_at",
            "status",
        )
        if k in row
    }


def classify(doc, task, key, actor, route, plan, row, machine):
    if not row.get("source"):
        return "unverified", "source_missing"
    if not current_records(
        [row], key, route["route_ref"], route["task_scopes"].get(key)
    ):
        return "stale", "scope_changed"
    if row.get("actor", actor) != actor:
        return "stale", "actor_changed"
    if row.get("subject_id") and row.get("check_id"):
        subjects = {
            c["check_id"]: c.get("subject_id") for c in (plan or {}).get("checks", [])
        }
        if row["check_id"] not in subjects:
            return "unverified", "subject_unknown"
        if subjects[row["check_id"]] != row["subject_id"]:
            return "stale", "subject_changed"
    if "candidate_ref" in row:
        if not plan:
            return "unverified", "candidate_unknown"
        if row["candidate_ref"] != plan["candidate_ref"]:
            return "stale", "candidate_changed"
    return readiness.evidence_status(doc, task, row, machine)


def comparison(doc, run, task, key, actor, action, route, evidence):
    history, active = (
        preflight_plan.observation_index(evidence, key, action)
        if evidence
        else ([], [])
    )
    runtime = run["execution"]["tasks"].get(key, {})
    binding = runtime.get("execution_bindings", {}).get(
        runtime.get("current_binding_id"), {}
    )
    machine = binding.get("machine") if action == "dispatch" else "local"
    plan = None
    checks = []
    try:
        plan = preflight_plan.current_plan(run, key, evidence, route)
    except LbError:
        checks.append(
            dict(
                check_id="plan", status="unverified", reason="verify_plan_authorization"
            )
        )
    for index, row in enumerate(active):
        status, reason = classify(doc, task, key, actor, route, plan, row, machine)
        checks.append(
            dict(
                check_id=row.get("check_id")
                or row.get("object")
                or row.get("id")
                or f"observation-{index + 1}",
                kind="observation",
                action=row.get("action", "shared"),
                status=status,
                reason=reason,
                source=row.get("source"),
                record=attribution(row),
            )
        )
    if not any(r.get("task_id") == key for r in active):
        checks.append(
            dict(
                check_id="task_readiness",
                kind="observation",
                action=action,
                status="missing",
                reason="no_task_observation",
            )
        )
    if plan:
        now = datetime.now(timezone.utc)
        for check in plan["checks"]:
            if plan["actor"] != actor:
                status, reason, source = "unverified", "actor_changed", None
            else:
                status, reason, source = preflight_plan.recorded_check(
                    doc, run, key, plan, check, now
                )
            checks.append(
                dict(
                    check_id=check["check_id"],
                    kind="self_check",
                    action=action,
                    subject_id=check["subject_id"],
                    candidate_ref=plan["candidate_ref"],
                    status=status,
                    reason=reason,
                    source=source,
                    authorization=plan["source"],
                )
            )
    return checks, [attribution(r) for r in history]


def rechecks(doc, task, key, checks, admission):
    if (
        task.human
        or task.effective_state not in {"pending", "active"}
        or doc.preflight
        or lifecycle.get(doc)["value"] != "active"
        or doc.sync_status != "synced"
        or admission["decision"] == "reconcile"
        or admission["checks"].get("confirmation") != "satisfied"
    ):
        return []
    result = []
    for check in checks:
        reason = check["reason"]
        if check.get("kind") == "self_check" and reason == "no_current_reply":
            try:
                execution.require_delegation(
                    doc, owner=check["subject_id"], task_id=key
                )
            except LbError:
                continue
            operation = "verify_recipient"
        elif (
            check.get("kind") == "observation"
            and admission["checks"].get("authorization") == "satisfied"
            and reason
            in {
                "criteria_changed",
                "input_changed",
                "skills_changed",
                "machine_changed",
                "expiry",
                "input_unavailable",
                "no_task_observation",
            }
        ):
            operation = "review_observation"
        else:
            continue
        item = {
            "check_id": check["check_id"],
            "action": check["action"],
            "operation": operation,
        }
        if item not in result:
            result.append(item)
    return result


def preflight_diff(root, log, *, task_id, actor, action):
    if not actor.strip():
        raise LbError("actor required", EXIT_USAGE)
    snap = query_snapshot(root, log, with_execution=True, load_dependencies=True)
    doc, run = snap.doc, snap.run
    try:
        task, _, _ = task_identity.lookup(doc, task_id)
    except LbError as exc:
        raise LbError("invalid_identity", EXIT_PATH) from exc
    route, evidence = query_route(snap)
    if not run or not route:
        raise LbError("Current Run route required", 4)
    admission = readiness.evaluate(doc, run, task_id, actor, action, live_checks=False)
    checks, history = comparison(
        doc, run, task, task_id, actor, action, route, evidence
    )
    recheck = rechecks(doc, task, task_id, checks, admission)
    gaps = [
        query_gap(
            c["reason"],
            c["check_id"],
            owner=c.get("subject_id") or actor,
            clear_when="Verify current scoped evidence.",
            next_action="review_check",
        )
        for c in checks
        if c["status"] != "reusable"
    ]
    gaps.extend(
        query_gap(k, task_id, next_action="review_readiness")
        for k, v in admission["checks"].items()
        if v == "blocked"
    )
    verify_query(snap, (route, evidence))
    lines = [f"{task_id} {action}: {admission['decision']} (offline)"]
    lines.extend(f"{c['check_id']}: {c['status']} ({c['reason']})" for c in checks)
    return dict(
        scope=query_scope(doc, task_id=task_id, route_ref=route["route_ref"]),
        actor=actor,
        action=action,
        decision="review" if gaps else "reuse",
        sources=views.query_sources(doc),
        history=history,
        gaps=gaps,
        checks=checks,
        recheck=recheck,
        readiness={
            "decision": admission["decision"],
            "checks": admission["checks"],
            "live": False,
        },
        text="\n".join(lines),
    )
