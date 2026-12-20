"""Conservative scheduling for one route. No reservation or delivery paths."""

import re

from logbook_cli import execution, lifecycle, task_authority, task_identity, views
from logbook_cli.commands.common import query_gap, query_scope
from logbook_cli.document import LbError
from logbook_cli.models import Field
from logbook_cli.services import (
    dependencies,
    herdr_capacity,
    readiness,
    resource_conflicts,
    run_ownership,
    task_coordination,
)
from logbook_cli.services import task_authority as authority
from logbook_cli.services.common import (
    SnapshotChanged,
    query_route,
    query_snapshot,
    verify_query,
)
from logbook_cli.services.route_evidence import active_records, current_records


def grant(evidence, route, key, actor, action):
    if not evidence or not route or not actor:
        return None
    grants = [
        r
        for r in active_records("grants", evidence["grants"])
        if r.get("task_id") == key
        and r.get("actor") == actor
        and r.get("action") == action
    ]
    current = current_records(
        grants, key, route["route_ref"], route["task_scopes"].get(key)
    )
    if (
        len(
            {
                (r.get("machine"), r.get("server"), r.get("working_directory"))
                for r in current
            }
        )
        > 1
    ):
        return None
    if (
        not current
        or any(r.get("status") == "revoked" for r in grants)
        or any(r.get("status") != "granted" for r in current)
    ):
        return None
    return current[-1]


def route_rows(doc, route, evidence):
    rows = views.query_tasks(doc)
    try:
        tasks = task_identity.bindings(doc)
        graph = dependencies.effective(doc)
        dependencies.validate(graph)
    except LbError as exc:
        tasks, graph = {}, {}
        problem = (
            "dependency_cycle"
            if "cycle" in exc.message
            else "dependency_missing"
            if "unknown dependency" in exc.message
            else "invalid_graph"
        )
    else:
        problem = None
    closed = object()
    frontier = None
    for row in rows:
        key = row["id"]
        row.update(
            task_id=key,
            seat=None,
            conflicts=[],
            reasons=[],
            clear_when=[],
            parallel=False,
            dependencies_met=False,
        )
        reasons = row["reasons"]
        if problem or key not in tasks:
            reasons.append(problem or "missing_identity")
            frontier = closed
            continue
        task = tasks[key][0]
        unmet = {
            dep: tasks[dep][0].effective_state
            for dep in graph[key]
            if tasks[dep][0].effective_state != "done"
        }
        row["dependencies_met"] = not unmet
        row["waiting_for"] = unmet
        row["parallel"] = task.text.startswith("🔀")
        if task.settled:
            reasons.append("settled")
            if frontier is not None and (not row["parallel"] or task.stage != frontier):
                frontier = closed
            continue
        if task.human:
            reasons.append("human_gate")
        if task.effective_state not in {"active", "pending"}:
            reasons.append(task.effective_state)
        if unmet:
            reasons.append(
                "dependency_cancelled"
                if "cancelled" in unmet.values()
                else "dependencies"
            )
        bypass = (
            task.human
            and any(
                a.kind is Field.STATUS
                and re.fullmatch(r"🔀\s*可越过\s*[:：]\s*\S.*", a.value)
                for a in task.annotations
            )
            and grant(evidence, route, key, "captain", "bypass") is not None
        )
        if bypass:
            continue
        if frontier is not None and (frontier != task.stage or not row["parallel"]):
            reasons.append("serial_gate")
            frontier = closed
        elif frontier is None:
            frontier = task.stage if row["parallel"] and not task.human else closed
        if task.human:
            frontier = closed
    return rows, tasks


def in_progress(rows, records):
    unfinished = {
        row["id"]
        for row in rows
        if row["status"] not in {"done", "cancelled", "not-applicable"}
    }
    outcomes = {
        f["operation_id"]: f["outcome"]
        for f in records.get("facts", [])
        if f["kind"] == "business-action"
    }
    busy = {
        row["id"]
        for row in rows
        if row["status"] in {"active", "blocked", "pause"} and not row["human"]
    }
    for op in records.get("operations", {}).values():
        task = execution.operation_task(op)
        if op["outcome"] == "unknown" or (
            op["outcome"] == "submitted"
            and op["request"].get("action") != "self-check"
            and outcomes.get(op["id"]) != "not_started"
            and (task in unfinished or op["id"] not in outcomes)
        ):
            busy.add(task)
    return busy


def placement(runtime, approval, route):
    binding = runtime.get("execution_bindings", {}).get(
        runtime.get("current_binding_id")
    )
    if binding:
        if (
            binding["subject"] != runtime["assignee"]
            or binding["assignment_revision"] != runtime["assignment_revision"]
        ):
            return None
        native = task_coordination.native_binding(binding)
        machine = native["machine"]
        directory = binding["work_context"]["working_directory"]
        authorized_dirs = [
            (g.get("machine_name") or g["machine"], p["path"])
            for g in route.get("directories", [])
            for p in g["paths"]
        ]
        if authorized_dirs and (machine, directory) not in authorized_dirs:
            return None
        if approval and (
            approval.get("machine", machine) != machine
            or approval.get("server", native["server"]) != native["server"]
            or approval.get("working_directory", directory) != directory
        ):
            return None
        return machine, native["server"], directory, native
    if approval and resource_conflicts.clean_name(approval.get("machine")):
        machine = approval.get("machine")
        directory = approval.get("working_directory")
        for group in route["directories"]:
            if (
                group.get("machine_name") or group["machine"]
            ) == machine and directory in [p["path"] for p in group["paths"]]:
                server = approval.get("server", "")
                if server == "" or resource_conflicts.clean_name(server):
                    return machine, server, directory, None
    return None


def admit(snapshot, row, task, runtime, actor, approval, live):
    key = row["id"]
    reasons = []
    if not approval or (runtime.get("assignee") or {}).get("kind") != "agent":
        return ["dispatch_authorization"]
    journal = authority.applicable_journal(task, runtime.get("authority", []))
    _, _, role, _, scope = task_authority.effective_scope(task, journal)
    if role != "sailor" or scope and scope.get("subject_id") != actor:
        reasons.append("execution_scope")
    try:
        execution.require_delegation(snapshot.doc, task_id=key, owner=actor)
    except LbError:
        reasons.append("ownership")
    result = readiness.evaluate(
        snapshot.doc, snapshot.run, key, actor, live_checks=live and not reasons
    )
    if result["decision"] != "ready":
        reasons.append(result["decision"])
        row["checks"] = result["checks"]
    return reasons


def clash(key, peers, scopes, seats):
    found = []
    for other in peers:
        if key not in scopes or other not in scopes:
            reason = "scope_unknown"
        elif seats.get(key) and seats[key] == seats.get(other):
            reason = "same_seat"
        else:
            reason = resource_conflicts.conflict(scopes[key], scopes[other])
        if reason:
            found.append({"task_id": other, "kind": reason})
    return found


def select(rows, scopes, seats, busy, capacity):
    proposed, selected, dispatchable = [], [], []
    available = {c["machine"]: c["remaining"] for c in capacity.values()}
    remaining = available.copy()
    used = sorted(busy, key=str)
    for row in rows:
        key = row["id"]
        if not row["eligible"] or key not in scopes:
            continue
        active = clash(key, used, scopes, seats)
        proposal_conflicts = clash(key, proposed, scopes, seats)
        if not active and not proposal_conflicts:
            proposed.append(key)
        if active:
            row["conflicts"] = active
            row["reasons"].append("conflict")
        if row["reasons"]:
            row["conflicts"].extend(proposal_conflicts)
            continue
        seat = row["seat"]
        machine = seat["machine"]
        if seat["kind"] == "new" and not available.get(machine):
            row["reasons"].append("capacity")
            continue
        dispatchable.append(key)
        conflicts = clash(key, selected, scopes, seats)
        if conflicts:
            row["conflicts"] = conflicts
            row["reasons"].append("conflict")
        elif seat["kind"] == "new" and not remaining[machine]:
            row["reasons"].append("capacity")
        else:
            selected.append(key)
            if seat["kind"] == "new":
                remaining[machine] -= 1
    return proposed, dispatchable, selected


def schedule_view(root, log, *, resources=None, live=False):
    snapshot = query_snapshot(root, log, with_execution=True, load_dependencies=True)
    doc, run = snapshot.doc, snapshot.run
    route, evidence = query_route(snapshot)
    rows, tasks = route_rows(doc, route, evidence)
    route_ref = route.get("route_ref")
    inputs = resource_conflicts.read_resources(doc, resources, route_ref, tasks)
    items, resource_problem = inputs
    records = run["execution"] if run else {}
    busy = in_progress(rows, records)
    global_blocks = []
    if not run or not route_ref or doc.sync_status != "synced":
        global_blocks.append("verify_route")
    if lifecycle.get(doc)["value"] != "active" or doc.preflight:
        global_blocks.append("inactive")
    if any(op["outcome"] == "unknown" for op in records.get("operations", {}).values()):
        global_blocks.append("reconcile")
    if any(r["identity_gap"] for r in rows):
        global_blocks.append("identity")
    scopes, seats, placements = {}, {}, {}
    targets = set()
    coordinator_checked = False
    for row in rows:
        key = row["id"]
        reasons = row["reasons"]
        if key in busy:
            reasons.append("in_flight")
            if "reconcile" in global_blocks:
                reasons.append("reconcile")
        row["eligible"] = not reasons
        if not row["eligible"] and key not in busy:
            continue
        runtime = records.get("tasks", {}).get(key, {})
        actor = (runtime.get("assignee") or {}).get("subject_id")
        approval = grant(evidence, route, key, actor, "dispatch")
        place = placement(runtime, approval, route)
        if place:
            machine, server, directory, native = place
            placements[key] = place
            if native:
                seats[key] = (machine, server, native["pane_id"])
            scope = resource_conflicts.normalize(items.get(key), machine, directory)
            if scope:
                scopes[key] = scope
        else:
            reasons.append("placement")
        if key not in scopes:
            reasons.append(resource_problem or "scope_unknown")
        if row["parallel"] and not grant(evidence, route, key, actor, "parallel"):
            reasons.append("parallel_authorization")
        if row["eligible"]:
            if (
                live
                and approval
                and not reasons
                and not global_blocks
                and not coordinator_checked
            ):
                coordinator_checked = True
                try:
                    run_ownership.require_coordinator(run)
                    if authority.guidance_held(None) and authority.guidance_held(
                        authority.caller()
                    ):
                        global_blocks.append("guidance_hold")
                except (LbError, OSError):
                    global_blocks.append("coordinator")
            reasons.extend(global_blocks)
            if not reasons:
                reasons.extend(
                    admit(snapshot, row, tasks[key][0], runtime, actor, approval, live)
                )
            if not reasons and place:
                targets.add(place[:2])
    if any(key not in scopes or key not in seats for key in busy):
        global_blocks.append("occupant_unverified")
        targets.clear()
    occupied = {seats[k] for k in busy if k in seats}
    capacity = herdr_capacity.schedule_capacity(doc.root, targets, occupied, live=live)
    for key, place in placements.items():
        record = capacity.get(place[:2])
        if record and key in scopes:
            scopes[key]["machine"] = record["machine"]
            if key in seats:
                seats[key] = (record["machine"], *seats[key][1:])
        elif live and key in busy and place[0] != "local" and targets:
            # Never assume two unresolved remote selectors are independent.
            scopes.pop(key, None)
    for row in rows:
        if row["reasons"]:
            continue
        key = row["id"]
        place = placements[key]
        machine, server, directory, native = place
        record = capacity.get((machine, server))
        if global_blocks:
            row["reasons"].extend(global_blocks)
        elif not record or record["unresolved"]:
            row["reasons"].append("capacity_unknown")
        elif native:
            if (server, native["pane_id"]) not in record[
                "occupied"
            ] or task_coordination.probe_session(
                dict(native, machine=record["machine"]), directory=directory
            ) != "idle":
                row["reasons"].append("seat_unverified")
            else:
                row["seat"] = dict(
                    kind="reuse",
                    machine=record["machine"],
                    server=server,
                    pane_id=native["pane_id"],
                )
        else:
            row["seat"] = dict(kind="new", machine=record["machine"])
    proposed, dispatchable, selected = select(rows, scopes, seats, busy, capacity)
    verify_query(snapshot, (route, evidence))
    if inputs != resource_conflicts.read_resources(doc, resources, route_ref, tasks):
        raise SnapshotChanged()
    return report(doc, route_ref, rows, capacity, proposed, dispatchable, selected)


CLEAR = {
    "occupant_unverified": "Verify current in-flight seats and resource coverage.",
    "in_flight": "Recover and verify the original work.",
    "serial_gate": "Settle the preceding group or confirm an applicable exception.",
    "human_gate": "Wait for the Admiral's decision.",
    "parallel_authorization": "Verify current parallel approval for this actor and task.",
    "dispatch_authorization": "Verify the assignment and current dispatch grant.",
    "ownership": "Resolve takeover or handoff before delegation.",
    "execution_scope": "Check the Sailor's current task scope.",
    "reconcile": "Reconcile the original operation without resending.",
    "blocked": "Resolve readiness or task blockers.",
    "pause": "Obtain a resume decision.",
    "capacity": "Wait for a verified free seat.",
    "capacity_unknown": "Run an authorized live capacity check and reconcile reservations.",
    "conflict": "Clear the conflicting resource or seat and refresh the scope.",
    "placement": "Verify the intended machine and working directory.",
    "seat_unverified": "Verify the bound session and working directory.",
    "dependencies": "Accept every prerequisite.",
    "dependency_cancelled": "Resolve the cancelled prerequisite with the owner.",
    "dependency_cycle": "Correct the cyclic dependency graph.",
    "dependency_missing": "Restore the missing prerequisite.",
    "inactive": "Check lifecycle and preflight holds.",
    "verify_route": "Verify the current route and synchronized projection.",
    "coordinator": "Verify the current Run coordinator.",
    "guidance_hold": "Resolve the guidance hold.",
    "identity": "Resolve missing or ambiguous task IDs.",
    "invalid_graph": "Verify task identities and dependency edges.",
    "missing_identity": "Identify the task before dispatch.",
    "unknown": "Verify the task disposition.",
}


def report(doc, route_ref, rows, capacity, proposed, dispatchable, selected):
    gaps, lines = [], []
    for row in rows:
        key = row["id"]
        row["selected"] = key in selected
        row["dispatchable"] = key in dispatchable
        row["proposed"] = key in proposed
        if row["selected"]:
            row["reasons"].append("verified_" + row["seat"]["kind"])
        for reason in row["reasons"]:
            if reason == "settled" or row["selected"]:
                continue
            clear = CLEAR.get(
                reason, "Refresh complete sourced resources against the current route."
            )
            row["clear_when"].append(clear)
            gaps.append(
                query_gap(
                    reason,
                    key or row["locator"],
                    owner="Captain",
                    clear_when=clear,
                    retry_safe=False if reason == "reconcile" else None,
                    next_action="recheck",
                )
            )
        lines.append(f"{key or row['locator']['line']}: {', '.join(row['reasons'])}")
    machines = {
        r["machine"]: {k: v for k, v in r.items() if k != "occupied"}
        for r in capacity.values()
    }
    return dict(
        scope=query_scope(doc, route_ref=route_ref),
        decision="preview",
        sources=views.query_sources(doc),
        gaps=gaps,
        candidates=rows,
        proposed_batch=proposed,
        dispatchable=dispatchable,
        selected=selected,
        capacity=list(machines.values()),
        text="\n".join(
            [
                "Selected: " + (", ".join(selected) or "none"),
                "Proposed: " + (", ".join(proposed) or "none"),
                *lines,
            ]
        ),
    )
