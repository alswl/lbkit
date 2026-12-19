"""Join Task rows to recorded execution without probing live seats."""

from logbook_cli import execution, execution_facts, unified
from logbook_cli.document import LbError


def confirmations(records):
    facts = {
        fact["operation_id"]: fact
        for fact in records["facts"]
        if fact["kind"] == "business-action"
    }
    attempts = {}
    for operation_id, operation in records["operations"].items():
        request = operation["request"]
        if request.get("action") == "self-check":
            continue
        task_id = execution.operation_task(operation)
        attempts.setdefault(task_id, []).append((operation_id, operation))
    result = {}
    for task_id, group in attempts.items():
        sequenced = [pair for pair in group if "dispatch_sequence" in pair[1]]
        if sequenced:
            operation_id, operation = max(
                sequenced, key=lambda pair: pair[1]["dispatch_sequence"]
            )
        elif len(group) == 1:
            operation_id, operation = group[0]
        else:
            # Older Runs did not record the order of attempts on the same binding.
            continue
        request = operation["request"]
        key = (
            task_id,
            request.get("binding_id"),
            request.get("session_id"),
            request.get("binding_digest"),
        )
        evidence = facts.get(operation_id)
        result[key] = {
            "operation_id": operation_id,
            "outcome": evidence["outcome"]
            if evidence and operation["outcome"] == "submitted"
            else operation["outcome"],
            "basis": evidence["source"]
            if evidence and operation["outcome"] == "submitted"
            else None,
            "binding_evidence": operation.get("binding_evidence"),
        }
        if (
            operation.get("provenance") == "takeover"
            and operation["outcome"] == "submitted"
        ):
            receipt = operation.get("receipt") or {}
            if receipt.get("business_action") == "started":
                result[key] |= {
                    "outcome": "started",
                    "takeover_actor": request.get("actor"),
                    "basis": receipt.get("source"),
                    "binding_evidence": operation.get("coordinator_evidence"),
                }
    return result


def execution_row(row, records, observed, *, unavailable=False, unverified=False):
    result = {
        "status": "unassigned",
        "assignee": None,
        "assignment_basis": None,
        "executor": None,
        "executor_machine": None,
        "binding": None,
        "confirmation": None,
        "start_status": "not_observed",
    }
    if row["human"]:
        return result | {"status": "human"}
    if unavailable:
        return result | {"status": "read_failed"}
    if unverified:
        return result | {"status": "unverified"}
    runtime = records.get("tasks", {}).get(row["id"], {})
    assignee = runtime.get("assignee")
    history = runtime.get("assignment_history", [])
    if assignee:
        result.update(
            status="unbound",
            assignee=assignee,
            assignment_basis=history[-1]["basis"] if history else None,
        )
    binding = runtime.get("execution_bindings", {}).get(
        runtime.get("current_binding_id")
    )
    takeover = observed.get((row["id"], None, None, None), {})
    actor = takeover.get("takeover_actor")
    takeover_result = {}
    if actor:
        projected = execution_facts.project(
            records["facts"], records, task_id=row["id"]
        )
        if (
            projected["takeover"]
            and not projected["release"]
            and projected["reported_owner"] == actor
        ):
            takeover_result = {
                "status": "confirmed",
                "start_status": "started",
                "executor": {"kind": "agent", "subject_id": actor},
                "executor_machine": takeover.get("binding_evidence"),
                "confirmation": takeover,
            }
    if binding is None:
        return result | takeover_result
    confirmation = observed.get(
        (row["id"], binding["id"], binding["session_id"], unified.digest(binding))
    )
    machine_evidence = (confirmation or {}).get("binding_evidence") or {
        "kind": "relative_local"
        if binding["machine"] == "local"
        else "recorded_selector",
        "machine_id": None,
        "verified_at": None,
    }
    result.update(
        status="unconfirmed",
        binding={
            key: binding[key]
            for key in (
                "id",
                "machine",
                "session_id",
                "adapter",
                "runtime_locator",
                "basis",
            )
        }
        | {
            "work_context": binding.get("work_context"),
            "recorded_observed_at": binding.get("observed_at"),
            "machine_evidence": machine_evidence,
        },
        confirmation=confirmation,
        start_status=(
            confirmation["outcome"]
            if confirmation and confirmation["outcome"] in {"started", "not_started"}
            else "not_observed"
        ),
    )
    if confirmation and confirmation["outcome"] == "started":
        result.update(
            status="confirmed",
            executor=binding["subject"],
            executor_machine=machine_evidence,
        )
    return result | takeover_result


def attach(doc, rows, cache, *, unavailable=False):
    from logbook_cli.services.run_ownership import view as coordinator_view

    if unavailable:
        for row in rows:
            row["execution"] = {
                "run_id": None,
                "run_coordinator": None,
                "execution_version": None,
                **execution_row(row, {}, {}, unavailable=True),
            }
        return
    path = doc.unified_state_path
    if path not in cache:
        try:
            run = unified.read(path, doc.root) if path else None
        except LbError:
            cache[path] = (None, None, None, {}, {}, True)
        else:
            records = run["execution"] if run else {}
            cache[path] = (
                run["identity"]["run_id"] if run else None,
                coordinator_view(records) if run else None,
                unified.section_token(run, "execution") if run else None,
                records,
                confirmations(records) if records else {},
                False,
            )
    run_id, coordinator, version, records, observed, unavailable = cache[path]
    for row in rows:
        row["execution"] = {
            "run_id": run_id,
            "run_coordinator": coordinator,
            "execution_version": version,
            **execution_row(
                row, records, observed, unavailable=unavailable, unverified=path is None
            ),
        }


def overview(rows):
    """One group per confirmed executor and verified machine reference."""
    unique = {}
    for row in rows:
        view = row["execution"]
        identity = (
            (view["run_id"] or row["path"], row["id"])
            if row["id"]
            else (row["path"], row["line"])
        )
        unique.setdefault(identity, row)
    tasks = list(unique.values())
    groups = {}
    attention = []
    for index, row in enumerate(tasks):
        view = row["execution"]
        executor = view["executor"]
        evidence = view["executor_machine"] or {}
        machine = evidence.get("machine_id") if executor else None
        machine_kind = evidence.get("kind") if machine else None
        executor_id = executor["subject_id"] if executor else None
        key = (
            machine_kind,
            machine,
            executor["kind"] if executor else None,
            executor_id,
        )
        group = groups.setdefault(
            key,
            {
                "machine_id": machine,
                "machine_evidence": machine_kind,
                "executor": executor,
                "task_indexes": [],
            },
        )
        group["task_indexes"].append(index)
        reasons = []
        if view["status"] in {"read_failed", "unverified"}:
            reasons.append(view["status"])
        if row["status"] == "active" and not row["human"] and not executor:
            reasons.append("active_without_executor")
        if executor and not machine:
            reasons.append("executor_machine_unverified")
        if reasons:
            attention.append({"task_index": index, "reasons": reasons})
    return {"tasks": tasks, "groups": list(groups.values()), "attention": attention}
