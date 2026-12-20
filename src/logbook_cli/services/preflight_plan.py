"""Authorized declarations of the self-checks a Task requires."""

import json
from pathlib import PurePosixPath

from logbook_cli import unified
from logbook_cli.adapters.herdr import validate_session_binding
from logbook_cli.document import (
    EXIT_REFUSED,
    EXIT_USAGE,
    LbError,
    require_preflight_clear,
)
from logbook_cli.lifecycle import get
from logbook_cli.records import single_line
from logbook_cli.repository import require_synced
from logbook_cli.services.agent_observation import _input
from logbook_cli.services.common import Result
from logbook_cli.services.route_evidence import (
    active_records,
    current_records,
    read_bound_evidence,
)
from logbook_cli.services.route_scope import route_scope


def declaration(payload):
    fields = {"actor", "scope_ref", "candidate_ref", "checks"}
    if not isinstance(payload, dict) or set(payload) != fields:
        raise LbError(
            "preflight plan requires actor, scope_ref, candidate_ref and checks",
            EXIT_USAGE,
        )
    for key in fields - {"checks"}:
        single_line(payload[key], key)
    checks = payload["checks"]
    if not isinstance(checks, list):
        raise LbError("preflight checks must be a list", EXIT_USAGE)
    seen = set()
    for row in checks:
        if not isinstance(row, dict) or set(row) - {
            "instruction",
            "binding_task_id",
            "environment",
        } != {"check_id", "subject_id"}:
            raise LbError(
                "each preflight check requires check_id and subject_id", EXIT_USAGE
            )
        check = single_line(row["check_id"], "check_id")
        if row["subject_id"] is not None:
            single_line(row["subject_id"], "subject_id")
        for field in ("instruction", "binding_task_id"):
            if field in row:
                single_line(row[field], field)
        if "environment" in row:
            environment = row["environment"]
            if (
                row["subject_id"] is None
                or not isinstance(environment, dict)
                or set(environment) != {"binding", "working_directory"}
            ):
                raise LbError("preparation environment requires an approved subject and native identity", EXIT_USAGE)
            validate_session_binding(environment["binding"])
            cwd = single_line(environment["working_directory"], "working_directory")
            if "\x00" in cwd or not PurePosixPath(cwd).is_absolute():
                raise LbError("preparation working directory must be absolute", EXIT_USAGE)
        if check in seen:
            raise LbError("duplicate preflight check", EXIT_USAGE)
        seen.add(check)
    return {**payload, "checks": sorted(checks, key=lambda row: row["check_id"])}


def _grant_diagnostic(approved, revoked, plan):
    def display(value):
        return json.dumps(value, sort_keys=True)

    def label(row):
        if "id" in row:
            return f"grant {display(row['id'])}"
        return f"grant with source {display(row.get('source'))}"

    if revoked:
        labels = ", ".join(sorted(label(row) for row in revoked))
        return f"preflight-plan authorization is revoked by {labels}"
    if not approved:
        return "missing current preflight-plan grant for this Task and actor"

    fields = ("candidate_ref", "checks")
    first = approved[0]
    conflicting_fields = [
        field
        for field in (*fields, "source")
        if any(row.get(field) != first.get(field) for row in approved)
    ]
    if conflicting_fields:
        details = []
        for row in approved:
            values = ", ".join(
                f"{field}={display(row.get(field))}" for field in conflicting_fields
            )
            details.append(f"{label(row)} ({values})")
        return "conflicting current preflight-plan grants: " + ", ".join(sorted(details))

    details = []
    for row in approved:
        values = ", ".join(
            f"{field}: declared={display(plan[field])}, granted={display(row.get(field))}"
            for field in fields
            if row.get(field) != plan[field]
        )
        details.append(f"{label(row)} ({values})")
    return "preflight-plan grant mismatch: " + ", ".join(sorted(details))


def grant_source(evidence, scope, task_id, plan, *, diagnose=False):
    """Match the complete check set, including an explicitly authorized empty set."""
    scope_ref = scope["task_scopes"].get(task_id)
    if evidence is None or scope_ref is None or scope_ref != plan["scope_ref"]:
        raise LbError(
            "preflight plan requires its current confirmed Task scope", EXIT_REFUSED
        )
    route_ref = scope["route_ref"]
    confirmations = current_records(
        active_records("confirmations", evidence["confirmations"]),
        task_id,
        route_ref,
        scope_ref,
    )
    if not confirmations or any(
        row.get("status") != "confirmed" for row in confirmations
    ):
        raise LbError(
            "confirm the current Task scope before declaring checks", EXIT_REFUSED
        )
    grant_rows = [
        row
        for row in active_records("grants", evidence["grants"])
        if row.get("task_id") == task_id
        and row.get("actor") == plan["actor"]
        and row.get("action") == "preflight-plan"
    ]
    approved = [
        row
        for row in current_records(grant_rows, task_id, route_ref, scope_ref)
        if row.get("status") == "granted"
    ]
    sources = {row["source"] for row in approved}
    revoked = [row for row in grant_rows if row.get("status") == "revoked"]
    if (
        len(sources) != 1
        or any(
            row.get("candidate_ref") != plan["candidate_ref"]
            or row.get("checks") != plan["checks"]
            for row in approved
        )
        or revoked
    ):
        raise LbError(
            _grant_diagnostic(approved, revoked, plan)
            if diagnose
            else "record authorization for this exact preflight check set",
            EXIT_REFUSED,
        )
    return sources.pop()


def current_plan(run, task_id, evidence, scope):
    managed = run.get("preflight", {})
    if task_id not in managed.get("enrolled", ()):
        return None
    stored = managed.get("plans", {}).get(task_id)
    if not isinstance(stored, dict) or "source" not in stored:
        raise LbError(
            "record the required preflight checks for this Task", EXIT_REFUSED
        )
    plan = declaration({key: value for key, value in stored.items() if key != "source"})
    if stored["source"] != grant_source(evidence, scope, task_id, plan):
        raise LbError(
            "preflight plan authorization changed; record it again", EXIT_REFUSED
        )
    return {**plan, "source": stored["source"]}


def save(root, log, task_id, input_file, token, dry_run=False):
    doc, _ = require_synced(root, log, task_id)
    plan = declaration(_input(doc, input_file))
    with unified.writer(doc.root, doc.path, dry_run):
        doc, task = require_synced(root, log, task_id)
        target, run = unified.locate(doc.root, doc.path, required=True)
        if unified.section_token(run, "execution") != token:
            raise LbError("execution version conflict; reread context", EXIT_REFUSED)
        require_preflight_clear(doc)
        if task.human or task.effective_state not in {"pending", "active"}:
            raise LbError("select a pending or active agent Task", EXIT_REFUSED)
        if get(doc)["value"] in {"paused", "completed", "terminated"}:
            raise LbError("lifecycle stops ordinary writes", EXIT_REFUSED)
        source = grant_source(
            read_bound_evidence(doc, run["identity"]),
            route_scope(doc),
            task_id,
            plan,
            diagnose=dry_run,
        )
        managed = run.setdefault("preflight", {"enrolled": [], "plans": {}})
        record = {**plan, "source": source}
        changed = (
            task_id not in managed["enrolled"]
            or managed["plans"].get(task_id) != record
        )
        if changed:
            if task_id not in managed["enrolled"]:
                managed["enrolled"].append(task_id)
            managed["plans"][task_id] = record
            if not dry_run:
                unified.publish_run(doc.root, target, run)
        return Result(
            {
                "changed": changed,
                "dry_run": dry_run,
                "task_id": task_id,
                "plan": record,
                "execution_version_token": token
                if dry_run
                else unified.section_token(run, "execution"),
            }
        )


def observation_index(evidence, task_id, action):
    """Keep source history separate from active shared and action-specific rows."""

    def applies(row):
        return (
            row.get("task_id") == task_id or row.get("scope") == "route"
        ) and row.get("action") in (None, action)

    observations = evidence["observations"]
    history = [r for r in observations if applies(r)]
    active = [r for r in active_records("observations", observations) if applies(r)]
    return history, active


def recorded_check(doc, run, task_id, plan, check, now):
    from logbook_cli.services import self_check

    owner = check["subject_id"]
    if owner is None:
        return "unverified", "subject_missing", None
    try:
        recipient = self_check.check_recipient(run, task_id, check)
        cached = self_check._cache(doc, run).get(
            (task_id, check["check_id"], owner, recipient.digest),
            scope_ref=plan["scope_ref"],
            candidate_ref=plan["candidate_ref"],
            check_ref=unified.digest({"check": check, "source": plan["source"]}),
            now=now,
        )
    except (LbError, OSError, ValueError):
        return "unverified", "recipient_unverified", None
    if cached:
        return (
            ("reusable", "verify_live_before_start", cached.source)
            if cached.status == "passed"
            else ("unverified", "failed", cached.source)
        )
    for op in run["execution"]["operations"].values():
        req = op["request"]
        if (
            req.get("action") == "self-check"
            and req.get("task_id") == task_id
            and req.get("check_id") == check["check_id"]
            and req.get("recipient") == owner
            and req.get("binding_digest") == recipient.digest
            and req.get("plan_digest") == unified.digest(plan)
            and op["outcome"] in ("submitted", "unknown")
        ):
            return "unverified", "inspect_original_reply", op["id"]
    if recipient.native["machine"] != "local" or not check.get("instruction"):
        return "unverified", "channel_or_instruction_missing", None
    return "missing", "no_current_reply", None
