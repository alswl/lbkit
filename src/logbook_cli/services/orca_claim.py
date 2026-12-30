"""Protected Orca delivery transitions for a peer-authenticating host broker."""

import math
import time
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe

from logbook_cli import state, unified
from logbook_cli.document import EXIT_REFUSED, LbError, safe_path

MAX_INSTRUCTION_BYTES = 1024 * 1024


def prefix(snapshot, count=None):
    entries = snapshot["entries"][:count]
    return {
        "count": len(entries), "sha256": unified.digest(entries),
        "limited": snapshot.get("limited", False), "source": snapshot.get("source"),
        "rows": [unified.digest(entry) for entry in entries],
    }


def continuation_offset(snapshot, baseline):
    """Find the end of the pinned interval in a complete or sliding window."""
    entries = snapshot["entries"]
    if baseline.get("source") is not None and snapshot.get("source") != baseline["source"]:
        raise LbError("Orca transcript source changed", EXIT_REFUSED)
    if not snapshot.get("limited") and not baseline.get("limited"):
        count = baseline["count"]
        if count <= len(entries) and unified.digest(entries[:count]) == baseline["sha256"]:
            return count
    elif snapshot.get("limited") and baseline.get("rows"):
        previous = baseline["rows"]
        current = [unified.digest(entry) for entry in entries]
        for size in range(min(len(previous), len(current)), 1, -1):
            shared = previous[-size:]
            if shared != current[:size]:
                continue
            # Without native entry IDs, short or recurring text is not an anchor.
            if len(set(shared)) < 2 or any(
                sum(rows[i:i + size] == shared for i in range(len(rows) - size + 1)) != 1
                for rows in (previous, current)
            ):
                break
            return size
    raise LbError(
        "Orca transcript does not strictly extend the verified prefix or retain a unique suffix",
        EXIT_REFUSED,
    )


def preparation_prefix(snapshot):
    if snapshot["state"] != "working":
        baseline = prefix(snapshot)
        if baseline["limited"] and len(set(baseline["rows"])) < 2:
            raise LbError("Orca limited transcript lacks a stable overlap anchor", EXIT_REFUSED)
        return baseline
    # The current tool turn can append to its own rows after this command returns.
    # Keep the last published user boundary, not the in-flight assistant tail.
    boundaries = [
        i + 1 for i, entry in enumerate(snapshot["entries"]) if entry.get("role") == "user"
    ]
    if not boundaries:
        raise LbError("Orca working transcript has no stable user boundary", EXIT_REFUSED)
    baseline = prefix(snapshot, boundaries[-1])
    if baseline["limited"] and len(set(baseline["rows"])) < 2:
        raise LbError("Orca limited transcript lacks a stable overlap anchor", EXIT_REFUSED)
    return baseline


def initial(source, challenge=None, baseline=None):
    return {
        "source": source,
        "challenge_sha256": sha256(challenge.encode()).hexdigest() if challenge else None,
        "baseline": prefix(baseline) if baseline is not None else None,
        "started": None, "result": None,
    }


def status(operation):
    if operation["outcome"] != "submitted":
        return "unknown" if operation["outcome"] == "unknown" else "not_submitted"
    claim = operation.get("claim") or {}
    if claim.get("result") is not None:
        return "result"
    if claim.get("started") is not None:
        return "started"
    return "awaiting_claim"


def current_binding(run, operation, session_id):
    request = operation["request"]
    if request["run_id"] != run["identity"]["run_id"]:
        raise LbError("Orca claim belongs to another Run", EXIT_REFUSED)
    task = run["execution"]["tasks"].get(request["task_id"], {})
    binding_id = request["binding_id"]
    binding = task.get("execution_bindings", {}).get(binding_id)
    if (
        binding is None
        or binding["adapter"] != "orca"
        or task.get("current_binding_id") != binding_id
        or task.get("assignment_revision") != binding["assignment_revision"]
        or task.get("assignee") != binding["subject"]
        or binding["session_id"] != session_id
        or request["session_id"] != session_id
        or unified.digest(binding) != request["binding_digest"]
    ):
        raise LbError("Orca claim binding no longer grants access", EXIT_REFUSED)
    return binding


def marker(operation, challenge, kind, result_digest=None):
    claim = operation["claim"]
    expected = claim["challenge_sha256"]
    if kind == "result" and claim.get("result_preparation"):
        expected = claim["result_preparation"]["challenge_sha256"]
    if sha256(challenge.encode()).hexdigest() != expected:
        raise LbError("Orca claim challenge does not match", EXIT_REFUSED)
    parts = [
        "lb-orca", kind, operation["receipt"]["message_id"],
        challenge,
    ]
    if result_digest is not None:
        parts.append(result_digest)
    return " ".join(parts)


def require_reply(snapshot, baseline, session_id, expected):
    if baseline is None or snapshot["session_id"] != session_id:
        raise LbError("Orca assistant transcript evidence is unavailable", EXIT_REFUSED)
    entries = snapshot["entries"]
    offset = continuation_offset(snapshot, baseline)
    matches = [index for index, entry in enumerate(entries) if entry.get("text") == expected]
    if len(matches) != 1 or matches[0] < offset:
        raise LbError("Orca challenge response is missing, ambiguous or replayed", EXIT_REFUSED)
    position = matches[0]
    match = entries[position]
    if snapshot["state"] != "done" and not (
        snapshot["state"] == "working"
        and any(entry.get("role") == "user" for entry in entries[position + 1:])
    ):
        raise LbError("Orca assistant transcript evidence is unavailable", EXIT_REFUSED)
    if (
        match["role"] != "assistant" or match["kind"] not in {"message", "text", "assistant"}
        or match.get("tools")
    ):
        raise LbError("Orca challenge response is not an assistant message", EXIT_REFUSED)
    return {
        "position": matches[0],
        "entry_sha256": unified.digest(match),
        "prefix": prefix(snapshot, None if snapshot["state"] == "done" else position + 1),
    }


def read_instruction(root, source, expected_sha256):
    path = safe_path(root, source, field="Orca instruction")
    try:
        data = state.read_regular(root, path, limit=MAX_INSTRUCTION_BYTES)
        if len(data) > MAX_INSTRUCTION_BYTES or sha256(data).hexdigest() != expected_sha256:
            raise ValueError
        return data.decode("utf-8")
    except (OSError, ValueError) as exc:
        raise LbError("Orca instruction is unavailable or changed", EXIT_REFUSED) from exc


def accept(root: Path, run, operation, session_id, challenge, reply):
    """Prepare a one-shot claim under the Run writer before releasing text."""
    current_binding(run, operation, session_id)
    if status(operation) != "awaiting_claim" or "claim" not in operation:
        raise LbError("Orca operation cannot be claimed", EXIT_REFUSED)
    claim = operation["claim"]
    evidence = require_reply(
        reply, claim.get("baseline"), session_id, marker(operation, challenge, "started"),
    )
    instruction = read_instruction(root, claim["source"], operation["request"]["message_digest"])
    return {
        **operation,
        "claim": {**claim, "started": evidence},
    }, instruction


def complete(run, operation, session_id, challenge, reply, result):
    """Bind an assistant result to the started operation, without a synthetic turn ID."""
    current_binding(run, operation, session_id)
    if status(operation) != "started" or not isinstance(result, str) or not result.strip():
        raise LbError("Orca operation has no eligible result", EXIT_REFUSED)
    claim = operation["claim"]
    digest = sha256(result.encode()).hexdigest()
    preparation = claim.get("result_preparation")
    if preparation and digest != preparation["sha256"]:
        raise LbError("Orca result content changed after preparation", EXIT_REFUSED)
    evidence = require_reply(
        reply, preparation["baseline"] if preparation else claim["started"].get("prefix"),
        session_id, marker(operation, challenge, "result", digest),
    )
    return {
        **operation,
        "claim": {**claim, "result": {**evidence, "sha256": digest}},
    }


def require_actionable(doc, task, task_id):
    from logbook_cli.document import require_preflight_clear
    from logbook_cli.lifecycle import get
    from logbook_cli.task_identity import lookup, task_dependencies

    require_preflight_clear(doc)
    if (
        task.human or task.effective_state not in {"pending", "active"}
        or get(doc)["value"] != "active"
        or any(
            lookup(doc, dep)[0].effective_state != "done"
            for dep in task_dependencies(doc, task, {"id": task_id})
        )
    ):
        raise LbError("Orca claim Task has blocked dependencies or Run state", EXIT_REFUSED)


def transition(
    root, log, operation_id, execution_token, *, verify_peer, result=None,
    challenge, owner_check=None, prepared=None,
):
    """Commit through a trusted broker using independent process and transcript evidence.

    The broker must authenticate the connection's process against the binding.
    Read the original transcript through Orca; callers supply no transcript fields.
    """
    from logbook_cli import execution as policy
    from logbook_cli.adapters import orca
    from logbook_cli.repository import read_document, require_synced
    from logbook_cli.services import orca_ownership

    doc = read_document(root, log)
    path, run = unified.locate(doc.root, doc.path, required=True)
    if unified.section_token(run, "execution") != execution_token:
        raise LbError("execution version conflict; reread Run", EXIT_REFUSED)
    execution = run["execution"]
    operation = execution["operations"].get(operation_id)
    if not operation or "claim" not in operation:
        raise LbError("Orca claim operation not found", EXIT_REFUSED)
    if owner_check is not None:
        owner_check(operation)
    if prepared is not None:
        operation = operation | {"claim": operation["claim"] | prepared}
    required_status = "awaiting_claim" if result is None else "started"
    if status(operation) != required_status:
        raise LbError("Orca operation has no eligible business transition", EXIT_REFUSED)
    task_id = operation["request"]["task_id"]
    current, task = require_synced(root, log, task_id)
    session_id = operation["request"]["session_id"]
    binding = current_binding(run, operation, session_id)
    require_actionable(current, task, task_id)
    policy.require_delegation(current, owner=binding["subject"]["subject_id"], task_id=task_id)
    executable = orca.configured_executable(root)
    orca.inspect(binding, executable)
    if verify_peer(binding) != session_id:
        raise LbError("Orca claim peer is outside the original session", EXIT_REFUSED)
    reply = orca.transcript(binding, executable)
    if result is None:
        updated, instruction = accept(
            doc.root, run, operation, session_id, challenge, reply
        )
        outcome = {"instruction": instruction, "business_status": "started"}
    else:
        updated = complete(run, operation, session_id, challenge, reply, result)
        outcome = {"result": updated["claim"]["result"], "business_status": "result"}
    orca.inspect(binding, executable)
    if verify_peer(binding) != session_id:
        raise LbError("Orca claim peer changed before commit", EXIT_REFUSED)
    with unified.retry_writer(doc.root, doc.path):
        path, run = unified.locate(doc.root, doc.path, required=True)
        fresh, fresh_task = require_synced(root, log, task_id)
        if (
            unified.section_token(run, "execution") != execution_token
            or fresh.data != current.data
        ):
            raise LbError("Run changed after Orca claim evidence checks", EXIT_REFUSED)
        require_actionable(fresh, fresh_task, task_id)
        if verify_peer(binding) != session_id:
            raise LbError("Orca claim peer changed before commit", EXIT_REFUSED)
        execution = run["execution"]
        with orca_ownership.reserve(
            fresh, run, task_id, binding, dry_run=False, require_existing=True
        ):
            execution["operations"][operation_id] = updated
            if result is None:
                execution.setdefault("facts", []).append({
                    "id": "orca-started:" + operation_id,
                    "kind": "business-action",
                    "source": {
                        "kind": "runtime_observation",
                        "ref": unified.digest({"session": session_id, "entry": updated["claim"]["started"]}),
                    },
                    "operation_id": operation_id,
                    "outcome": "started",
                })
            unified.publish_run(doc.root, path, run)
            return outcome | {"version_token": unified.section_token(run, "execution")}


def notice_operation(run, notice, message_id):
    matches = [
        operation for operation in run["execution"]["operations"].values()
        if (operation.get("notification") or {}).get("notice") == notice
        and (operation.get("receipt") or {}).get("message_id") == message_id
        and "claim" in operation
    ]
    if len(matches) != 1:
        raise LbError("No unique delivered Orca notice for this Logbook and message ID", EXIT_REFUSED)
    return matches[0]


def context(root, log, notice, message_id, timeout=30):
    from logbook_cli.repository import read_document
    from logbook_cli.services.orca_delivery import persisted_receipt

    if not math.isfinite(timeout) or not 0 <= timeout <= 60:
        raise LbError("Orca receipt wait must be between 0 and 60 seconds", EXIT_REFUSED)
    doc = read_document(root, log, load_dependencies=False)
    deadline = time.monotonic() + timeout
    while True:
        _, run = unified.locate(doc.root, doc.path, required=True)
        matches = [
            op for op in run["execution"]["operations"].values()
            if (op.get("notification") or {}).get("notice") == notice and "claim" in op
        ]
        if len(matches) != 1:
            raise LbError("No unique Orca notice in this Logbook", EXIT_REFUSED)
        operation = matches[0]
        current_binding(run, operation, operation["request"]["session_id"])
        if operation["outcome"] == "submitted":
            notice_operation(run, notice, message_id)
            return {
                "operation_id": operation["id"], "business_status": status(operation),
                "version_token": unified.section_token(run, "execution"),
            }
        remaining = deadline - time.monotonic()
        if operation["outcome"] != "unknown" or remaining <= 0:
            raise LbError("Original Orca receipt not published; coordinator must reconcile without resend", EXIT_REFUSED)
        try:
            receipt = persisted_receipt(notice)
        except LbError:
            pass
        else:
            if receipt["message_id"] != message_id:
                raise LbError("Original Orca message ID differs from the received notice", EXIT_REFUSED)
        time.sleep(min(0.2, remaining))


def result_content(root, result_file):
    original = safe_path(root, result_file, field="Orca result")
    try:
        data = state.read_regular(root, original, limit=MAX_INSTRUCTION_BYTES)
        if len(data) > MAX_INSTRUCTION_BYTES or not data.strip():
            raise ValueError
        return data.decode("utf-8")
    except (OSError, ValueError) as exc:
        raise LbError("Orca result is unavailable, empty or too large", EXIT_REFUSED) from exc


def prepare(root, log, notice, message_id, execution_token, anchor_pid, result_file=None):
    from logbook_cli.adapters import orca
    from logbook_cli.repository import read_document
    from logbook_cli.services import (
        captain_handoff,
        orca_delivery,
        orca_ownership,
        orca_peer,
        orca_resume,
    )

    doc = read_document(root, log)
    _, run = unified.locate(doc.root, doc.path, required=True)
    if unified.section_token(run, "execution") != execution_token:
        raise LbError("execution version conflict; reread Run", EXIT_REFUSED)
    operation = notice_operation(run, notice, message_id)
    request = operation["request"]
    binding = current_binding(run, operation, request["session_id"])
    claim = operation["claim"]
    kind = "started" if result_file is None else "result"
    result_digest = None
    if result_file is None:
        if status(operation) != "awaiting_claim":
            raise LbError("Orca notice already has a claim outcome", EXIT_REFUSED)
    else:
        if status(operation) != "started" or "result_preparation" in claim or "peer" not in claim:
            raise LbError("Orca operation cannot prepare another result", EXIT_REFUSED)
        if anchor_pid is None:
            anchor_pid = claim["peer"]["pid"]
        if anchor_pid != claim["peer"]["pid"]:
            raise LbError("Orca result requires the original process anchor", EXIT_REFUSED)
        result_digest = sha256(result_content(doc.root, result_file).encode()).hexdigest()
    executable = orca.configured_executable(doc.root)
    orca.inspect(binding, executable)
    if anchor_pid is None:
        anchor_pid = orca_peer.auto_anchor(orca.native_agent(binding, executable))
    peer = orca_peer.anchor(anchor_pid, binding)
    if result_file is not None and peer != claim["peer"]:
        raise LbError("Orca result process anchor changed", EXIT_REFUSED)
    snapshot = orca.transcript(binding, executable)
    baseline = preparation_prefix(snapshot)
    if result_file is not None:
        claimed = claim["started"]["prefix"]
        if continuation_offset(snapshot, claimed) > baseline["count"]:
            raise LbError("Orca result transcript changed since pickup", EXIT_REFUSED)
    challenge = token_urlsafe(32)
    if result_file is None:
        updated_claim = claim | {
            "peer": peer, "baseline": baseline,
            "challenge_sha256": sha256(challenge.encode()).hexdigest(),
        }
    else:
        updated_claim = claim | {
            "result_preparation": {
                "baseline": baseline, "sha256": result_digest,
                "challenge_sha256": sha256(challenge.encode()).hexdigest(),
            },
        }
    orca.inspect(binding, executable)
    if orca_peer.anchor(anchor_pid, binding) != peer:
        raise LbError("Orca process anchor changed before challenge commit", EXIT_REFUSED)
    updated = operation | {"claim": updated_claim}
    digest = sha256(challenge.encode()).hexdigest()
    assistant_reply = marker(updated, challenge, kind, result_digest)
    with unified.retry_writer(doc.root, doc.path):
        _, run = unified.locate(doc.root, doc.path, required=True)
        if unified.section_token(run, "execution") != execution_token:
            raise LbError("Run changed after Orca preparation checks", EXIT_REFUSED)
        if orca_peer.anchor(anchor_pid, binding) != peer:
            raise LbError("Orca process anchor changed before challenge commit", EXIT_REFUSED)
        with orca_ownership.reserve(
            doc, run, request["task_id"], binding, dry_run=False, require_existing=True,
        ):
            captain_handoff.save(
                orca_delivery.receipt_dir(notice), {
                    "operation_sha256": unified.digest(operation),
                    "run_id": run["identity"]["run_id"],
                    "log": str(doc.path),
                    "message_id": message_id,
                    "reply_sha256": sha256(assistant_reply.encode()).hexdigest(),
                    "peer": peer,
                    "kind": kind,
                    "prepared": updated_claim,
                }, "challenge-" + digest,
            )
    orca_resume.schedule(doc.root, doc.path, notice, digest)
    return {
        "operation_id": operation["id"], "challenge": challenge,
        "assistant_reply": assistant_reply, "resume_scheduled": True,
        "version_token": execution_token,
    }


def receive(root, log, notice, message_id, execution_token, challenge, result_file=None):
    import json

    from logbook_cli.repository import read_document
    from logbook_cli.services import captain_handoff, orca_delivery, orca_peer

    doc = read_document(root, log, load_dependencies=False)
    _, run = unified.locate(doc.root, doc.path, required=True)
    operation = notice_operation(run, notice, message_id)
    digest = sha256(challenge.encode()).hexdigest()
    try:
        ticket = json.loads(captain_handoff.trusted_file(
            orca_delivery.receipt_dir(notice) / ("challenge-" + digest)
        ))
        if (
            ticket["operation_sha256"] != unified.digest(operation)
            or ticket["run_id"] != run["identity"]["run_id"]
            or ticket["log"] != str(doc.path)
            or ticket["kind"] != ("started" if result_file is None else "result")
        ):
            raise ValueError
        peer = ticket["peer"]
        prepared = ticket["prepared"]
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise LbError("Orca challenge is unknown, superseded or already used", EXIT_REFUSED) from exc
    result = result_content(doc.root, result_file) if result_file is not None else None

    def owner_check(current):
        if current != operation:
            raise LbError("Orca notice preparation changed", EXIT_REFUSED)

    return transition(
        root, log, operation["id"], execution_token,
        verify_peer=lambda binding: orca_peer.require_anchor(peer, binding),
        result=result, challenge=challenge, owner_check=owner_check, prepared=prepared,
    )


def recover(root, log, notice, message_id, execution_token, challenge):
    """Recover a committed response without replaying its start transaction."""
    from logbook_cli import execution as policy
    from logbook_cli.adapters import orca
    from logbook_cli.repository import read_document, require_synced
    from logbook_cli.services import orca_ownership, orca_peer

    doc = read_document(root, log, load_dependencies=False)
    _, run = unified.locate(doc.root, doc.path, required=True)
    operation = notice_operation(run, notice, message_id)
    claim = operation["claim"]
    if status(operation) != "started" or not claim.get("peer"):
        raise LbError("Orca response recovery requires a started operation without a result", EXIT_REFUSED)
    marker(operation, challenge, "started")
    session = operation["request"]["session_id"]
    binding = current_binding(run, operation, session)
    orca_peer.require_anchor(claim["peer"], binding)
    orca.inspect(binding, orca.configured_executable(doc.root))
    with unified.retry_writer(doc.root, doc.path):
        _, run = unified.locate(doc.root, doc.path, required=True)
        if unified.section_token(run, "execution") != execution_token:
            raise LbError("execution version conflict; reread Run", EXIT_REFUSED)
        current = notice_operation(run, notice, message_id)
        if current != operation or current_binding(run, current, session) != binding:
            raise LbError("Orca recovery operation or binding changed", EXIT_REFUSED)
        task_id = operation["request"]["task_id"]
        fresh, task = require_synced(root, log, task_id)
        require_actionable(fresh, task, task_id)
        policy.require_delegation(fresh, owner=binding["subject"]["subject_id"], task_id=task_id)
        with orca_ownership.reserve(
            fresh, run, task_id, binding, dry_run=False, require_existing=True,
        ):
            orca_peer.require_anchor(claim["peer"], binding)
            instruction = read_instruction(doc.root, claim["source"], operation["request"]["message_digest"])
    return {
        "operation_id": operation["id"], "instruction": instruction,
        "business_status": "started", "recovered": True, "version_token": execution_token,
    }
