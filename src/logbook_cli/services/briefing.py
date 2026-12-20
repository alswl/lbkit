"""Offline briefing from one body and recorded execution evidence."""

from logbook_cli import lifecycle, views
from logbook_cli.commands.common import query_gap, query_scope
from logbook_cli.document import LbError
from logbook_cli.models import Field
from logbook_cli.repository import artifact_refs
from logbook_cli.services.common import query_route, query_snapshot, verify_query
from logbook_cli.services.readiness import unresolved_operation
from logbook_cli.services.schedule import CLEAR, grant, route_rows


def summarize(snapshot, route, evidence):
    doc = snapshot.doc
    phase = lifecycle.get(doc)["value"]
    counts, stages = views.briefing_counts(doc)
    rows, _ = route_rows(doc, route, evidence)
    try:
        current = {r["line"]: r for r in views.task_rows(doc)}
    except LbError:
        current = {}
    tasks = {t.line: t for s in doc.stages if s.is_delivery for t in s.tasks}
    runtimes = (snapshot.execution or {}).get("tasks", {})
    deliveries, blockers, humans, gaps = [], [], [], []
    first = None
    if doc.markdown_authority and doc.sync_status != "synced":
        gaps.append(
            query_gap(
                "projection_" + doc.sync_status,
                "projection",
                next_action="review_markdown",
            )
        )
    for row, observed in zip(rows, snapshot.execution_rows(rows)):
        key = row["id"]
        line = row["locator"]["line"]
        task = tasks[line]
        runtime = runtimes.get(key, {})
        owner = (
            "Admiral"
            if task.human
            else (runtime.get("assignee") or {}).get("subject_id")
        )
        who = {"task_id": key, "locator": row["locator"], "owner": owner}
        if row["identity_gap"]:
            gaps.append(query_gap(row["identity_gap"], row["locator"]))
        for ref in artifact_refs(task):
            provenance = runtime.get("result_sources", {}).get(ref, {})
            source = provenance.get("source", {})
            deliveries.append(
                {
                    **who,
                    "ref": ref,
                    "version_ref": provenance.get("version_ref"),
                    "binding_id": source.get("binding_id"),
                    "subject_id": source.get("subject_id"),
                    "observed_at": provenance.get("observed_at"),
                    "freshness": "historical" if source else "unknown",
                }
            )
        row.update(
            who,
            text=current.get(line, {}).get("text", task.text),
            execution_status=observed["status"],
            observation_freshness="historical"
            if observed.get("binding")
            else "unknown",
            observed_at=(observed.get("binding") or {}).get("recorded_observed_at"),
        )
        if task.settled:
            continue
        if task.human:
            humans.append(who)
        reasons = row["reasons"]
        if phase != "active" or doc.preflight:
            reasons.append("inactive")
        if not route or not evidence:
            reasons.append("verify_route")
        elif not task.human and not grant(evidence, route, key, owner, "dispatch"):
            reasons.append("dispatch_authorization")
        if (
            snapshot.execution
            and doc.markdown_authority
            and unresolved_operation(snapshot.execution, key, across_tasks=True)
        ):
            reasons.append("reconcile")
        if row["identity_gap"]:
            reasons.append("identity")
        if doc.markdown_authority and doc.sync_status != "synced":
            reasons.append("sync_required")
        notes = [
            a.value
            for a in task.annotations
            if a.kind is Field.BLOCKER and a.value.strip()
        ]
        conditions = [
            CLEAR.get(
                code,
                "Review current Markdown and explicitly synchronize before dispatch.",
            )
            for code in reasons
        ]
        row["clear_when"] = conditions
        if reasons:
            blockers.append(
                {
                    **who,
                    "reasons": reasons,
                    "conditions": notes,
                    "clear_when": conditions,
                    "waiting_for": row.get("waiting_for", {}),
                }
            )
        if first is None:
            first = {
                **who,
                "status": row["status"],
                "reasons": reasons,
                "authorized": None,
                "next_action": "review_blockers" if reasons else "check_schedule",
                "clear_when": conditions,
            }
    return dict(
        lifecycle=phase,
        counts=counts,
        stages=stages,
        tasks=rows,
        human_pending=humans,
        deliveries=deliveries,
        blockers=blockers,
        next=first,
        gaps=gaps,
        freshness={
            "projection": doc.sync_status,
            "live": False,
            "markdown": "current",
            "monitoring": "historical" if snapshot.monitoring else "unknown",
        },
    )


def briefing(root, log):
    snapshot = query_snapshot(
        root, log, with_execution=True, with_monitoring=True, load_dependencies=True
    )
    route, evidence = query_route(snapshot)
    data = summarize(snapshot, route, evidence)
    verify_query(snapshot, (route, evidence))
    counts = data["counts"]
    lines = [
        f"{data['lifecycle']} / {counts['done']}/{counts['total']} / {snapshot.doc.sync_status}"
    ]
    for stage in data["stages"]:
        lines.append(
            f"{stage['stage']}: {stage['counts']['done']}/{stage['counts']['total']}"
        )
    lines.extend(
        f"{b['task_id'] or b['locator']['line']} ({b['owner'] or 'unknown'}): {', '.join(b['reasons'])} {' '.join(b['clear_when'])}"
        for b in data["blockers"]
    )
    if data["next"]:
        lines.append(f"Next check: {data['next']['next_action']} (offline)")
    return dict(
        scope=query_scope(snapshot.doc, route_ref=route.get("route_ref")),
        decision="review",
        sources=views.query_sources(snapshot.doc),
        text="\n".join(lines),
        **data,
    )
