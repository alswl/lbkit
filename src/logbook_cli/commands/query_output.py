"""Render query results and map semantic failures at the CLI boundary."""

from logbook_cli.query_contract import QueryFailure, query_failure_fields, query_result
from logbook_cli.services.common import Result

EXITS = {
    "invalid_input": 2,
    "missing_or_ambiguous": 3,
    "duplicate_identity": 3,
    "invalid_identity": 3,
    "missing_identity": 3,
    "refused": 4,
    "inconsistent_snapshot": 4,
    "denied": 5,
}
ERRORS = {2: "invalid_input", 3: "missing_or_ambiguous", 4: "refused", 5: "denied"}


def query_output(data, text):
    return Result(query_result(**data), text=text.rstrip() + "\n")


def query_error(error, *, unknown_delivery=False):
    """Render a safe reason without echoing paths, messages or credentials."""
    if isinstance(error, QueryFailure):
        reason = error.reason
        code = EXITS[reason]
        fields = query_failure_fields(reason, scope=error.scope, effects=error.effects)
    else:
        code = error.code
        reason = "unknown_delivery" if unknown_delivery else ERRORS.get(code, "failed")
        if code == 3 and error.message in {
            "duplicate_identity",
            "invalid_identity",
            "missing_identity",
        }:
            reason = error.message
        fields = query_failure_fields(reason)
    return Result(fields, code=code, text=f"{reason}\n")


def capabilities(data):
    lines = [f"{data['layout']} / {data['projection']}"]
    locator = data["locator"]
    if locator:
        lines.append(f"{locator['task_id']} {locator['path']}:{locator['line']}")
    lines.extend(
        f"{name}: {op['reason'] or op['context'] or 'no token'}"
        for name, op in data["operations"].items()
    )
    return query_output(data, "\n".join(lines))


def briefing(data):
    counts = data["counts"]
    projection = data["freshness"]["projection"]
    lines = [f"{data['lifecycle']} / {counts['done']}/{counts['total']} / {projection}"]
    for stage in data["stages"]:
        lines.append(
            f"{stage['stage']}: {stage['counts']['done']}/{stage['counts']['total']}"
        )
    lines.extend(
        f"{b['task_id'] or b['locator']['line']} ({b['owner'] or 'unknown'}): "
        f"{', '.join(b['reasons'])} {' '.join(b['clear_when'])}"
        for b in data["blockers"]
    )
    if data["next"]:
        lines.append(f"Next check: {data['next']['next_action']} (offline)")
    return query_output(data, "\n".join(lines))


def schedule(data):
    lines = [
        "Selected: " + (", ".join(data["selected"]) or "none"),
        "Proposed: " + (", ".join(data["proposed_batch"]) or "none"),
    ]
    lines.extend(
        f"{row['id'] or row['locator']['line']}: {', '.join(row['reasons'])}"
        for row in data["candidates"]
    )
    return query_output(data, "\n".join(lines))


def recovery(data):
    lines = [
        f"{r['id'] or r['locator']['line']}: {r['next_action']} ({r['session_source']})"
        for r in data["tasks"]
    ]
    lines.extend(f"{g['object']}: {g['code']}" for g in data["gaps"])
    return query_output(data, "\n".join(lines) or "No tasks")


def preflight_diff(data):
    task_id = data["scope"]["task_id"]
    lines = [f"{task_id} {data['action']}: {data['readiness']['decision']} (offline)"]
    lines.extend(
        f"{c['check_id']}: {c['status']} ({c['reason']})" for c in data["checks"]
    )
    return query_output(data, "\n".join(lines))


def ownership(data):
    lines = [
        f"{data['scope']['task_id']}: {data['decision']} / "
        f"responsibility: {data['executor'] or 'unknown'}",
        "Permission: verify with task execution-check",
    ]
    if data["handoff"]["missing"]:
        lines.append("Missing: " + ", ".join(data["handoff"]["missing"]))
    return query_output(data, "\n".join(lines))


def result_status(data):
    prior = data["prior_failure"]
    failure = prior["failure"] if isinstance(prior, dict) else prior
    return query_output(
        data,
        f"{data['scope']['task_id']}: {data['decision']} / "
        f"{data['completion']} / prior failure: {failure}",
    )


def dispatch_check(data):
    data = dict(data)
    seat = data.pop("seat") or "unverified"
    steps = " -> ".join(data["steps"] + data["pending_operations"])
    return query_output(data, f"{data['scope']['task_id']}: {seat} | {steps}")


def instance_status(data):
    steps = " -> ".join(data["steps"]) or "complete"
    return query_output(
        data,
        f"{data['workflow']} {data['paths']['main']} receipt={data['receipt']} "
        f"bindings={data['bindings']} {steps}",
    )


def stack_use(data):
    return query_output(
        data,
        f"{data['decision']} {data['sources'][0]} sync_required={data['sync_required']}\n"
        f"{data['diff']}preview {data['preview']}",
    )
