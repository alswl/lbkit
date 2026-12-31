"""Read and record scoped Task execution authority."""

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from logbook_cli import execution, unified
from logbook_cli import task_authority as policy
from logbook_cli.document import (
    EXIT_REFUSED,
    LbError,
    require_preflight_clear,
    safe_path,
)
from logbook_cli.lifecycle import get
from logbook_cli.services import captain_handoff, run_ownership
from logbook_cli.services.common import Result, load
from logbook_cli.task_identity import bindings, criteria, task_dependencies

NAMESPACE = "lbkit-task-authority"
NEXT = {
    "ALLOWED": None,
    "INVALID_REQUEST": "CORRECT_REQUEST",
    "TASK_NOT_FOUND": "RESOLVE_TASK_ID",
    "TASK_AMBIGUOUS": "RESOLVE_TASK_ID",
    "STATE_UNAVAILABLE": "READ_CURRENT_STATE",
    "CAPTAIN_EXECUTION_NOT_AUTHORIZED": "DISPATCH_TO_SAILOR",
    "CAPTAIN_TAKEOVER_EXECUTION_NOT_AUTHORIZED": "REQUEST_ADMIRAL_DECISION",
    "MANAGEMENT_SCOPE_UNVERIFIED": "VERIFY_CURRENT_COORDINATOR_AND_ASSIGNMENT",
    "ROLE_MISMATCH": "ROUTE_TO_ASSIGNED_ROLE",
    "OPERATION_NOT_GRANTED": "REQUEST_ADMIRAL_DECISION",
    "GRANT_INACTIVE": "REQUEST_ADMIRAL_DECISION",
    "ASSIGNMENT_MISMATCH": "VERIFY_OR_REBIND",
    "LIVE_IDENTITY_UNVERIFIED": "VERIFY_OR_REBIND",
    "GUIDANCE_HOLD": "FOLLOW_RECOVERY",
    "TAKEOVER_RESTRICTED": "INSPECT_TASK_OWNERSHIP_AND_RESOLVE_TAKEOVER",
    "UNKNOWN_DELIVERY": "RECONCILE_DELIVERY",
    "TASK_NOT_ACTIONABLE": "RECHECK_TASK",
    "EXECUTION_SCOPE_UNKNOWN": "RESOLVE_SCOPE",
}


def error(code, status):
    return Result(
        {"schema_version": 1, "error": {"code": code, "next_action": NEXT[code]}},
        status,
    )


def caller():
    try:
        return captain_handoff.caller()
    except (LbError, OSError):
        return None


def guidance_held(identity):
    registry = captain_handoff.load(captain_handoff.authority())
    if identity is None:
        return any(item["phase"] != "released" for item in registry.values())
    return captain_handoff.active_for(registry, identity) is not None


def binding_matches(binding, identity):
    locator = binding.get("runtime_locator", {})
    return (
        identity is not None
        and binding.get("machine") == "local"
        and binding.get("session_id") == identity["session_id"]
        and locator.get("server") == identity["server"]
        and all(
            locator.get(key) == os.environ.get("HERDR_" + key.upper())
            for key in ("workspace_id", "tab_id", "pane_id")
        )
    )


def management_read_decision(state, runtime, identity, targets, active):
    current = run_ownership.view(state or {})["current"]
    if not current or (runtime.get("assignee") or {}).get("kind") != "agent":
        return "MANAGEMENT_SCOPE_UNVERIFIED"
    expected = current["coordinator"]
    if identity is None or any(
        identity.get(key) != expected[key]
        for key in ("server", "socket", "session_id", "runtime")
    ):
        return "LIVE_IDENTITY_UNVERIFIED"
    try:
        verified = run_ownership.caller(expected_machine=expected["machine_id"])
    except (LbError, OSError, ValueError):
        return "LIVE_IDENTITY_UNVERIFIED"
    if verified != expected:
        return "LIVE_IDENTITY_UNVERIFIED"
    # A restrictive grant history for this session and repository takes priority.
    if any(
        event["kind"] == "grant"
        and event["session_id"] == expected["session_id"]
        and "read" in event["operations"]
        and set(targets) <= set(event["repositories"])
        and event not in active
        for event in (entry["event"] for entry in runtime.get("authority", []))
    ):
        return "GRANT_INACTIVE"
    return "MANAGEMENT_READ_ALLOWED"


def decision(
    doc,
    task,
    task_id,
    item,
    runtime,
    state,
    authority,
    active,
    actor,
    operation,
    targets,
    *,
    management_read=False,
):
    repos, _, role, _, scope = authority
    local = False
    owner = runtime.get("assignee") or {}
    restricted = False
    if state:
        _, _, current = execution.read(doc)
        projected = execution.projection(current, state, task_id=task_id)
        restricted = projected["restricted"]
        local = (
            actor == "captain"
            and operation in ("read", "edit")
            and not management_read
            and "local_scope" in (projected.get("takeover") or {})
        )
        if projected["unresolved_operations"]:
            return "UNKNOWN_DELIVERY"
        if projected["restricted"] and actor == "sailor":
            try:
                execution.require_delegation(
                    doc, task_id=task_id, owner=owner.get("subject_id")
                )
            except LbError:
                return "TAKEOVER_RESTRICTED"
        if (
            projected["restricted"]
            and actor == "captain"
            and (
                projected["release"]
                or projected["reported_owner"] != current["captain"]
            )
        ):
            return "TAKEOVER_RESTRICTED"
    elif actor == "sailor":
        try:
            execution.require_delegation(
                doc, task_id=task_id, owner=owner.get("subject_id")
            )
        except LbError:
            return "TAKEOVER_RESTRICTED"
    identity = None if local else caller()
    if guidance_held(identity):
        return "GUIDANCE_HOLD"
    try:
        require_preflight_clear(doc)
        deps = task_dependencies(doc, task, item)
        if (
            get(doc)["value"] != "active"
            or task.effective_state not in {"pending", "active"}
            or doc.markdown_authority
            and doc.sync_status != "synced"
            or any(bindings(doc)[dep][0].effective_state != "done" for dep in deps)
        ):
            return "TASK_NOT_ACTIONABLE"
    except (LbError, KeyError):
        return "TASK_NOT_ACTIONABLE"
    if role is None:
        return "EXECUTION_SCOPE_UNKNOWN"
    if set(targets) - set(repos):
        return "OPERATION_NOT_GRANTED"
    if local:
        from logbook_cli.local_scope import current as local_scope
        from logbook_cli.local_scope import revoked
        from logbook_cli.services.skill_capabilities import approved_execution_directory

        selected = local_scope(
            projected, current["captain"], task_id, operation, policy.now()
        )
        if not selected:
            return "GRANT_INACTIVE"
        directory = selected["directory"]
        if (
            task.human
            or task.effective_state != "active"
            or len(repos) != 1
            or repos != [selected["repository"]]
            or scope is not None
            or revoked(runtime.get("authority", []), repos[0], operation)
            or str(Path(directory).resolve()) != directory
            or not Path(directory).is_dir()
        ):
            return "OPERATION_NOT_GRANTED"
        try:
            approved_execution_directory(
                doc,
                task,
                {
                    "machine": "local",
                    "work_context": {
                        "working_directory": directory,
                        "repository_ref": repos[0],
                    },
                },
            )
        except LbError:
            return "OPERATION_NOT_GRANTED"
        if (
            not doc.markdown_authority
            or runtime.get("current_binding_id")
            and (
                runtime.get("execution_bindings", {})
                .get(runtime["current_binding_id"], {})
                .get("machine")
                != "local"
            )
        ):
            return "OPERATION_NOT_GRANTED"
        return "LOCAL_TAKEOVER_ALLOWED"
    if management_read:
        if role != "sailor" or scope is not None:
            return "MANAGEMENT_SCOPE_UNVERIFIED"
        return management_read_decision(state, runtime, identity, targets, active)
    if actor == "captain":
        choices = active + ([scope] if role == "captain" and scope else [])
        matching = [
            event
            for event in choices
            if set(targets) <= set(event["repositories"])
            and (operation is None or operation in event["operations"])
        ]
        if operation is None:
            # Role eligibility is independent of whether any one grant covers every repo.
            matching = choices
        if identity is not None and any(
            event["session_id"] == identity["session_id"] for event in matching
        ):
            return "ALLOWED"
        if choices:
            return "LIVE_IDENTITY_UNVERIFIED" if matching else "OPERATION_NOT_GRANTED"
        journal = runtime.get("authority", [])
        if any(entry["event"]["kind"] == "grant" for entry in journal):
            return "GRANT_INACTIVE"
        if restricted:
            return "CAPTAIN_TAKEOVER_EXECUTION_NOT_AUTHORIZED"
        return "CAPTAIN_EXECUTION_NOT_AUTHORIZED"
    if actor != role:
        return "ROLE_MISMATCH"
    if actor == "admiral":
        # The CLI cannot prove an interactive human identity by a role flag.
        return "LIVE_IDENTITY_UNVERIFIED"
    if owner.get("kind") != "agent":
        return "ASSIGNMENT_MISMATCH"
    binding = runtime.get("execution_bindings", {}).get(
        runtime.get("current_binding_id"), {}
    )
    if scope:
        if owner.get("subject_id") != scope["subject_id"]:
            return "ASSIGNMENT_MISMATCH"
        if operation and operation not in scope["operations"]:
            return "OPERATION_NOT_GRANTED"
    elif operation in {"review", "decide"}:
        return "OPERATION_NOT_GRANTED"
    if (
        binding.get("assignment_revision") != runtime.get("assignment_revision")
        or binding.get("subject") != owner
        or not binding_matches(binding, identity)
    ):
        return "LIVE_IDENTITY_UNVERIFIED"
    return "ALLOWED"


def applicable_journal(task, journal):
    current = criteria(task)
    return [
        entry
        for entry in journal
        if entry["criteria"] == current or entry["event"]["kind"] == "revoke"
    ]


def query(
    root,
    log,
    task_id,
    actor=None,
    operation=None,
    repo=(),
    *,
    check=False,
    management_read=False,
):
    if (
        (check and actor not in policy.ROLES)
        or (operation is not None and operation not in policy.OPERATIONS)
        or (
            management_read and (not check or actor != "captain" or operation != "read")
        )
        or any(not value.strip() for value in repo)
    ):
        return error("INVALID_REQUEST", 2)
    try:
        doc = load(root, log)
        _, run = unified.locate(doc.root, doc.path)
    except (LbError, OSError, ValueError):
        return error("STATE_UNAVAILABLE", 5)
    try:
        matched = bindings(doc).get(task_id)
    except LbError as exc:
        if "duplicate task identity" in str(exc):
            return error("TASK_AMBIGUOUS", 3)
        return error("STATE_UNAVAILABLE", 5)
    if matched is None:
        return error("TASK_NOT_FOUND", 3)
    task, _, item = matched
    state = run["execution"] if run else None
    runtime = state["tasks"].get(task_id, {}) if state else {}
    journal = runtime.get("authority", [])
    current = applicable_journal(task, journal)
    authority = policy.effective_scope(task, current)
    repos, kind, role, reason, scope = authority
    active = policy.grants_at(current, repos, policy.now())
    eligible = active + ([scope] if role == "captain" and scope else [])
    assignment = runtime.get("assignee")
    saved = runtime.get("execution_bindings", {}).get(runtime.get("current_binding_id"))
    value = {
        "schema_version": 1,
        "task_id": task_id,
        "responsibility": {"kind": kind, "repositories": repos},
        "executor": {
            "role": role,
            "reason_code": reason,
            "basis_refs": ["authority:" + scope["id"]]
            if scope
            else ["policy:default@1"],
        },
        "assignment": {
            "subject_id": assignment["subject_id"],
            "revision": runtime["assignment_revision"],
        }
        if assignment
        else None,
        "binding": {
            "binding_id": saved["id"],
            "assignment_revision": saved["assignment_revision"],
            "machine_id": saved["machine"],
            "session_id": saved["session_id"],
            "observation": "stale",
        }
        if saved
        else None,
        "captain": {
            "role_eligible": bool(eligible),
            "eligible_operations": sorted(
                {op for event in eligible for op in event["operations"]}
            ),
            "grant_refs": [event["id"] for event in active],
        },
        "authorization_history": journal,
        "result_history": [
            {
                "ref": ref,
                "source": source,
                "authority": next(
                    (
                        entry["assessment"]
                        for entry in journal
                        if entry["event"]["kind"] == "result"
                        and entry["event"]["ref"] == ref
                    ),
                    {"status": "unknown"},
                ),
            }
            for ref, source in sorted(runtime.get("result_sources", {}).items())
        ],
        "decision": None,
    }
    if not check:
        return Result(value)
    targets = sorted(set(repo)) if repo else repos
    try:
        code = decision(
            doc,
            task,
            task_id,
            item,
            runtime,
            state,
            authority,
            active,
            actor,
            operation,
            targets,
            management_read=management_read,
        )
    except (LbError, OSError, ValueError):
        return error("STATE_UNAVAILABLE", 5)
    local_allowed = code == "LOCAL_TAKEOVER_ALLOWED"
    if local_allowed:
        code = "ALLOWED"
        value["captain"]["role_eligible"] = True
        value["captain"]["eligible_operations"] = sorted(
            set(value["captain"]["eligible_operations"]) | {operation}
        )
    management_allowed = code == "MANAGEMENT_READ_ALLOWED"
    if management_allowed:
        code = "ALLOWED"
    value["decision"] = {
        "allowed": code == "ALLOWED",
        "level": "operation" if operation else "role",
        "actor": actor,
        "operation": operation,
        "repositories": targets,
        "code": code,
        "next_action": NEXT[code],
    }
    if local_allowed:
        value["decision"]["basis"] = "explicit_local_takeover"
    if management_allowed:
        value["decision"]["basis"] = "current_run_coordinator"
    return Result(value, 0 if code == "ALLOWED" else 4)


def challenge(run, task, task_id, prior, event):
    return json.dumps(
        {
            "namespace": NAMESPACE,
            "run_id": run["identity"]["run_id"],
            "log": run["identity"]["log_path"],
            "task_id": task_id,
            "criteria": criteria(task),
            "prior": unified.digest(prior),
            "event": event,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


def verify(doc, signature_file, message, *, namespace=NAMESPACE):
    base = captain_handoff.authority()
    try:
        signers = captain_handoff.trusted_file(base / captain_handoff.SIGNERS)
        signature = safe_path(
            doc.root, signature_file, field="--signature-file"
        ).read_bytes()
        with tempfile.TemporaryDirectory(dir=doc.root) as directory:
            signers_path = Path(directory) / "signers"
            signature_path = Path(directory) / "signature"
            signers_path.write_bytes(signers)
            signature_path.write_bytes(signature)
            result = subprocess.run(
                [
                    "ssh-keygen",
                    "-Y",
                    "verify",
                    "-f",
                    str(signers_path),
                    "-I",
                    "admiral",
                    "-n",
                    namespace,
                    "-s",
                    str(signature_path),
                ],
                input=message,
                capture_output=True,
                timeout=10,
                check=False,
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LbError(
            "Admiral signature verification is unavailable", EXIT_REFUSED
        ) from exc
    if result.returncode != 0:
        policy.facts.refuse(
            "Admiral signature could not be verified for this Task event"
        )
    return hashlib.sha256(signature).hexdigest()


def assess_result(task, runtime, current, event, recorded):
    source = runtime.get("result_sources", {}).get(event["ref"])
    if not source:
        policy.facts.refuse("record result-source before assessing Task authority")
    raw = source["source"]
    producer = (
        runtime.get("execution_bindings", {})
        .get(raw.get("binding_id"), {})
        .get("subject", raw)
    )
    if producer.get("subject_id") != event["subject_id"]:
        policy.facts.refuse(
            "result authority evidence disagrees with the recorded producer"
        )
    when = policy.instant(event["performed_at"])
    if when > recorded or when > policy.instant(source["observed_at"]):
        policy.facts.refuse(
            "result execution must precede its observation and assessment"
        )
    if any(entry["event"].get("ref") == event["ref"] for entry in current):
        policy.facts.refuse("result authority assessment is immutable")
    repos = policy.repositories(task)
    if (repos and not event["repositories"]) or set(event["repositories"]) - set(repos):
        policy.facts.refuse("result operation must name its Task repository scope")
    visible = [
        entry for entry in current if policy.instant(entry["recorded_at"]) <= when
    ]
    _, _, role, _, scope = policy.effective_scope(task, visible)
    grants = policy.grants_at(visible, repos, when)
    for allowed in grants + ([scope] if role == "captain" and scope else []):
        if (
            event["actor"] == "captain"
            and event["subject_id"] == allowed["subject_id"]
            and event["operation"] in allowed["operations"]
            and set(event["repositories"]) <= set(allowed["repositories"])
        ):
            return {"status": "authorized", "basis_ref": allowed["id"]}
    if event["actor"] == "captain" and role is not None:
        return {"status": "unauthorized"}
    return {"status": "unknown"}


def record(
    root, log, task_id, input_file, execution_token, signature_file=None, dry_run=False
):
    from logbook_cli.repository import require_synced
    from logbook_cli.services.agent_observation import _input
    from logbook_cli.services.task_coordination import initial_runtime

    doc, _ = require_synced(root, log, task_id)
    event = _input(doc, input_file)
    with unified.writer(doc.root, doc.path, dry_run or signature_file is None):
        doc, task = require_synced(root, log, task_id)
        path, run = unified.locate(doc.root, doc.path, required=True)
        if execution_token != unified.section_token(run, "execution"):
            policy.facts.refuse("execution version conflict; reread context")
        runtimes = run["execution"]["tasks"]
        runtime = runtimes.get(task_id, initial_runtime())
        journal = runtime.get("authority", [])
        policy.validate_event(event, journal)
        recorded = policy.now()
        kind = event["kind"]
        repos = policy.repositories(task)
        if kind == "scope" and (task.human or sorted(event["repositories"]) != repos):
            policy.facts.refuse(
                "scope must match the current Task responsibility markers"
            )
        if kind == "grant" and (
            task.human
            or not set(event["repositories"]) <= set(repos)
            or policy.instant(event["expires_at"]) <= recorded
        ):
            policy.facts.refuse(
                "grant requires current Task repositories, operations and a future expiry"
            )
        message = challenge(run, task, task_id, journal, event)
        if signature_file is None:
            return Result({"challenge": message.decode()}, text=message.decode())
        signature_digest = verify(doc, signature_file, message)
        entry = {
            "event": event,
            "criteria": criteria(task),
            "recorded_at": recorded.isoformat(),
            "signature_sha256": signature_digest,
        }
        if kind == "result":
            if any(old["event"].get("ref") == event["ref"] for old in journal):
                policy.facts.refuse("result authority assessment is immutable")
            entry["assessment"] = assess_result(
                task,
                runtime,
                applicable_journal(task, journal),
                event,
                recorded,
            )
        updated = [*journal, entry]
        policy.validate_journal(updated)
        runtimes[task_id] = {**runtime, "authority": updated}
        if not dry_run:
            unified.publish_run(doc.root, path, run)
        return {
            "task_id": task_id,
            "record": entry,
            "dry_run": dry_run,
            "version_token": execution_token
            if dry_run
            else unified.section_token(run, "execution"),
        }


def responsibility(task, runtime, projection, captain):
    """Separate policy responsibility from live permission for a specific action."""
    journal = applicable_journal(task, runtime.get("authority", []))
    repos, kind, role, reason, scope = policy.effective_scope(task, journal)
    active = policy.grants_at(journal, repos, policy.now())
    if projection["takeover"]:
        owner = (
            projection["reported_owner"]
            if projection["handoff_reported_complete"]
            else captain
        )
    else:
        owner = (runtime.get("assignee") or {}).get("subject_id")
        if role == "admiral":
            owner = "Admiral"
        elif role == "captain":
            owner = captain
    return {
        "executor": owner,
        "policy_role": role,
        "scope_kind": kind,
        "repositories": repos,
        "reason": reason,
        "active_grants": [g["id"] for g in active],
        "operation_permission": None,
        "check": "task execution-check",
        "captain_edit_requires_check": True,
        "captain_edit_lane_closed": bool(projection["release"]),
    }
