"""Native Herdr pickup of an instruction deliberately absent from its wake."""

import time
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe

from logbook_cli import execution, records, state, unified
from logbook_cli.adapters import codex_replies
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.repository import require_synced
from logbook_cli.services import orca_claim, orca_ownership, orca_peer, run_ownership

WAKE = "lb-herdr-bridge-ready"
WAKE_DIGEST = sha256(WAKE.encode()).hexdigest()


def new_wake():
    token = token_urlsafe(32)
    return token, sha256(token.encode()).hexdigest()


def revoked(operation):
    return (
        operation.get("request", {}).get("delivery") == "herdr_claim"
        and operation.get("herdr_pickup", {}).get("revoked") is not None
    )


def redact_wake(value, wake):
    if isinstance(value, str):
        return value.replace(wake, "[bridge correlation redacted]")
    if isinstance(value, dict):
        return {redact_wake(key, wake): redact_wake(item, wake) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_wake(item, wake) for item in value]
    return value


def instruction_digest(root, path):
    data = state.read_regular(root, path, limit=orca_claim.MAX_INSTRUCTION_BYTES)
    if len(data) > orca_claim.MAX_INSTRUCTION_BYTES or not data.strip():
        raise LbError("Herdr bridge instruction is empty or too large", EXIT_REFUSED)
    try:
        data.decode("utf-8")
    except UnicodeError as exc:
        raise LbError("Herdr bridge instruction is not UTF-8", EXIT_REFUSED) from exc
    return sha256(data).hexdigest()


def probe(binding, ready_text=None):
    """Refuse before a native send unless the bound local Codex journal is readable."""
    try:
        directory = Path(binding["work_context"]["working_directory"])
        if binding["machine"] != "local" or not directory.is_absolute():
            raise ValueError
        capability = codex_replies.read_reply(
            binding["session_id"], directory, "", None, datetime.min.replace(tzinfo=timezone.utc),
            require_completed_turn=True,
            decode_reply=lambda text, _, when: (
                codex_replies.Reply("passed", when.isoformat(), sha256(text.encode()).hexdigest(), "")
                if text.strip() and (ready_text is None or text == ready_text) else None
            ),
            continue_after_no_match=True,
        )
        if not isinstance(capability, codex_replies.Reply):
            raise ValueError
        return capability.observed_at
    except (KeyError, OSError, ValueError, LbError) as exc:
        raise LbError("Herdr bridge target lacks verified local Codex result evidence", EXIT_REFUSED) from exc


def bound_caller(binding):
    identity = run_ownership.caller()
    locator = binding["runtime_locator"]
    if (
        binding["machine"] != "local" or identity["runtime"] != "codex"
        or identity["session_id"] != binding["session_id"]
        or any(locator[key] != identity[key] for key in ("server", "workspace_id", "tab_id", "pane_id"))
        or Path.cwd().resolve() != Path(binding["work_context"]["working_directory"]).resolve()
    ):
        raise LbError("Herdr pickup caller is not the bound native Codex session", EXIT_REFUSED)
    return orca_peer.process_anchor(orca_peer.auto_anchor("codex"))


def active_turn(binding, operation):
    try:
        initialized = datetime.fromisoformat(operation["binding_evidence"]["verified_at"])
        claim = operation["herdr_pickup"]
        digest = claim.get("wake_sha256")
        if digest is None:
            if not claim.get("started"):
                raise LbError("Uncorrelated historical Herdr wake must be revoked", EXIT_REFUSED)
            digest = WAKE_DIGEST
        observed = codex_replies.read_reply(
            binding["session_id"], Path(binding["work_context"]["working_directory"]),
            operation["id"], digest, initialized, active_only=True,
        )
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise LbError("Herdr pickup native turn is unavailable", EXIT_REFUSED) from exc
    if not isinstance(observed, codex_replies.ActiveTurn):
        raise LbError("Herdr pickup requires the active native turn for the inert wake", EXIT_REFUSED)
    return observed.turn_id


def scope(run, task_id, operation_id):
    ex = run["execution"]
    operation = ex["operations"].get(operation_id)
    runtime = ex["tasks"].get(task_id, {})
    binding = orca_ownership.active_binding(ex, task_id)
    request = operation.get("request", {}) if operation else {}
    if (
        not binding or not operation or request.get("delivery") != "herdr_claim"
        or request.get("run_id") != run["identity"]["run_id"] or request.get("task_id") != task_id
        or request.get("binding_id") != binding["id"] or request.get("binding_digest") != unified.digest(binding)
        or binding["assignment_revision"] != runtime.get("assignment_revision")
        or binding["subject"] != runtime.get("assignee")
    ):
        raise LbError("Herdr pickup binding or assignment does not match the operation", EXIT_REFUSED)
    return operation, binding


def pickup(root, log, task_id, operation_id, recover=False):
    doc, _ = require_synced(root, log, task_id)
    deadline = time.monotonic() + 30
    while True:
        _, run = unified.locate(doc.root, doc.path, required=True)
        operation, binding = scope(run, task_id, operation_id)
        if revoked(operation):
            raise LbError("Herdr pickup was revoked", EXIT_REFUSED)
        peer = bound_caller(binding)
        if operation["outcome"] == "submitted":
            break
        if operation["outcome"] != "unknown" or time.monotonic() >= deadline:
            raise LbError("Herdr wake receipt is unavailable; reconcile without resend", EXIT_REFUSED)
        time.sleep(0.2)
    turn = active_turn(binding, operation)
    with unified.retry_writer(doc.root, doc.path):
        fresh, task = require_synced(root, log, task_id)
        path, run = unified.locate(doc.root, doc.path, required=True)
        current, current_binding = scope(run, task_id, operation_id)
        if revoked(current):
            raise LbError("Herdr pickup was revoked", EXIT_REFUSED)
        if (
            current != operation or current_binding != binding or bound_caller(binding) != peer
            or active_turn(binding, current) != turn
        ):
            raise LbError("Herdr pickup scope changed", EXIT_REFUSED)
        orca_claim.require_actionable(fresh, task, task_id)
        execution.require_delegation(fresh, owner=binding["subject"]["subject_id"], task_id=task_id)
        claim = operation["herdr_pickup"]
        prior = claim.get("started")
        proof = {"peer": peer, "turn_id": turn}
        if (recover and prior != proof) or (not recover and prior is not None):
            raise LbError("Herdr pickup recovery requires the original process and native turn", EXIT_REFUSED)
        instruction = orca_claim.read_instruction(
            fresh.root, claim["source"], operation["request"]["message_digest"],
        )
        if not recover:
            run["execution"]["operations"][operation_id] = operation | {
                "herdr_pickup": claim | {"started": proof},
            }
            run["execution"]["facts"].append({
                "id": "herdr-pickup:" + operation_id, "kind": "business-action",
                "operation_id": operation_id, "outcome": "started",
                "source": {"kind": "runtime_observation", "ref": unified.digest(proof)},
            })
            unified.publish_run(fresh.root, path, run)
    return {"operation_id": operation_id, "instruction": instruction, "recovered": recover}


def revoke(root, log, task_id, operation_id, execution_token, basis):
    records.single_line(basis, "basis")
    doc, _ = require_synced(root, log, task_id)
    caller = run_ownership.caller()
    with unified.retry_writer(doc.root, doc.path):
        path, run = unified.locate(doc.root, doc.path, required=True)
        if unified.section_token(run, "execution") != execution_token:
            raise LbError("execution version conflict; reread Run", EXIT_REFUSED)
        run_ownership.require_coordinator(run)
        operation, binding = scope(run, task_id, operation_id)
        if (
            run_ownership.caller() != caller or caller["server"] != binding["runtime_locator"]["server"]
            or binding["machine"] != "local"
        ):
            raise LbError("Herdr bridge revoke requires a coordinator on the target server", EXIT_REFUSED)
        claim = operation["herdr_pickup"]
        if operation["outcome"] != "submitted" or claim.get("started") is not None:
            raise LbError("Only a submitted unclaimed Herdr wake can be revoked", EXIT_REFUSED)
        if not revoked(operation):
            run["execution"]["operations"][operation_id] = operation | {
                "herdr_pickup": claim | {"revoked": {
                    "basis": basis, "actor": caller, "at": datetime.now(timezone.utc).isoformat(),
                }},
            }
            unified.publish_run(doc.root, path, run)
        return {"operation_id": operation_id, "revoked": True,
                "version_token": unified.section_token(run, "execution")}


def ready(root, log, task_id, binding_id, ready_text):
    from logbook_cli.services import captain_handoff

    doc, _ = require_synced(root, log, task_id)
    _, run = unified.locate(doc.root, doc.path, required=True)
    caller = run_ownership.caller()
    run_ownership.require_coordinator(run)
    binding = orca_ownership.active_binding(run["execution"], task_id)
    if (
        not binding or binding.get("adapter", "herdr") != "herdr"
        or binding["id"] != binding_id or binding["machine"] != "local"
        or binding["runtime_locator"]["server"] != caller["server"]
    ):
        raise LbError("Readiness requires the current local Herdr target", EXIT_REFUSED)
    _, agent = captain_handoff.live_agent(caller["server"], binding["runtime_locator"]["pane_id"])
    if agent["runtime"] != "codex" or agent["session_id"] != binding["session_id"]:
        raise LbError("Herdr target lacks the bound native Codex identity", EXIT_REFUSED)
    return {"ready": True, "session_id": binding["session_id"], "observed_at": probe(binding, ready_text)}
