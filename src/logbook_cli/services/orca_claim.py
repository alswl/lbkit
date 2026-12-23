"""Protected Orca delivery transitions for a peer-authenticating host broker."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from logbook_cli import state, unified
from logbook_cli.document import EXIT_REFUSED, LbError, safe_path

MAX_INSTRUCTION_BYTES = 1024 * 1024


@dataclass(frozen=True)
class NativeReply:
    """Evidence from a trusted native transcript reader, never a CLI input."""

    session_id: str
    entry_id: str
    position: int
    role: str
    text: str


def initial(source, challenge):
    return {
        "source": source, "challenge_sha256": sha256(challenge.encode()).hexdigest(),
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
    if sha256(challenge.encode()).hexdigest() != operation["claim"]["challenge_sha256"]:
        raise LbError("Orca claim challenge does not match", EXIT_REFUSED)
    parts = [
        "lb-orca", kind, operation["receipt"]["message_id"],
        challenge,
    ]
    if result_digest is not None:
        parts.append(result_digest)
    return " ".join(parts)


def require_reply(reply, session_id, expected):
    if (
        reply.session_id != session_id
        or reply.role != "assistant"
        or not reply.entry_id
        or type(reply.position) is not int
        or reply.position < 0
        or reply.text.strip() != expected
    ):
        raise LbError("Orca assistant transcript evidence does not match", EXIT_REFUSED)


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
    require_reply(reply, session_id, marker(operation, challenge, "started"))
    claim = operation["claim"]
    instruction = read_instruction(root, claim["source"], operation["request"]["message_digest"])
    return {
        **operation,
        "claim": {**claim, "started": {"entry_id": reply.entry_id, "position": reply.position}},
    }, instruction


def complete(run, operation, session_id, challenge, reply, result):
    """Bind an assistant result to the started operation, without a synthetic turn ID."""
    current_binding(run, operation, session_id)
    if status(operation) != "started" or not isinstance(result, str) or not result.strip():
        raise LbError("Orca operation has no eligible result", EXIT_REFUSED)
    claim = operation["claim"]
    digest = sha256(result.encode()).hexdigest()
    require_reply(reply, session_id, marker(operation, challenge, "result", digest))
    if (reply.entry_id == claim["started"]["entry_id"]
        or reply.position <= claim["started"]["position"]):
        raise LbError("Orca result requires fresh assistant evidence", EXIT_REFUSED)
    return {
        **operation,
        "claim": {**claim, "result": {"entry_id": reply.entry_id, "sha256": digest}},
    }


def transition(root, log, operation_id, execution_token, *, verify_peer, read_reply, result=None):
    """Commit through a trusted broker using independent process and transcript evidence.

    The broker must authenticate the connection's process against the binding.
    The transcript reader must supply original assistant entry identity and order.
    Neither callback is exposed as a caller-supplied CLI argument.
    """
    from logbook_cli import execution as policy
    from logbook_cli.adapters import orca
    from logbook_cli.document import require_preflight_clear
    from logbook_cli.lifecycle import get
    from logbook_cli.repository import read_document, require_synced
    from logbook_cli.services import orca_delivery, orca_ownership
    from logbook_cli.task_identity import lookup, task_dependencies

    doc = read_document(root, log)
    with unified.writer(doc.root, doc.path):
        path, run = unified.locate(doc.root, doc.path, required=True)
        if unified.section_token(run, "execution") != execution_token:
            raise LbError("execution version conflict; reread Run", EXIT_REFUSED)
        execution = run["execution"]
        operation = execution["operations"].get(operation_id)
        if not operation or "claim" not in operation:
            raise LbError("Orca claim operation not found", EXIT_REFUSED)
        required_status = "awaiting_claim" if result is None else "started"
        if status(operation) != required_status:
            raise LbError("Orca operation has no eligible business transition", EXIT_REFUSED)
        task_id = operation["request"]["task_id"]
        current, task = require_synced(root, log, task_id)
        if task.human or task.effective_state not in {"pending", "active"}:
            raise LbError("Orca claim Task is no longer actionable", EXIT_REFUSED)
        session_id = operation["request"]["session_id"]
        binding = current_binding(run, operation, session_id)
        require_preflight_clear(current)
        if get(current)["value"] != "active" or any(
            lookup(current, dep)[0].effective_state != "done"
            for dep in task_dependencies(current, task, {"id": task_id})
        ):
            raise LbError("Orca claim Task has blocked dependencies or Run state", EXIT_REFUSED)
        policy.require_delegation(current, owner=binding["subject"]["subject_id"], task_id=task_id)
        with orca_ownership.reserve(
            current, run, task_id, binding, dry_run=False, require_existing=True
        ):
            orca.inspect(binding)
            if verify_peer(binding) != session_id:
                raise LbError("Orca claim peer is outside the original session", EXIT_REFUSED)
            challenge = orca_delivery.claim_challenge(operation["notification"]["notice"])
            reply = read_reply(binding, operation, challenge)
            if result is None:
                updated, instruction = accept(
                    doc.root, run, operation, session_id, challenge, reply
                )
                outcome = {"instruction": instruction, "business_status": "started"}
            else:
                updated = complete(run, operation, session_id, challenge, reply, result)
                outcome = {"result": updated["claim"]["result"], "business_status": "result"}
            orca.inspect(binding)
            if verify_peer(binding) != session_id:
                raise LbError("Orca claim peer changed before commit", EXIT_REFUSED)
            execution["operations"][operation_id] = updated
            if result is None:
                execution.setdefault("facts", []).append({
                    "id": "orca-started:" + operation_id,
                    "kind": "business-action",
                    "source": {
                        "kind": "runtime_observation",
                        "ref": unified.digest({"session": session_id, "entry": reply.entry_id}),
                    },
                    "operation_id": operation_id,
                    "outcome": "started",
                })
            unified.publish_run(doc.root, path, run)
            return outcome | {"version_token": unified.section_token(run, "execution")}
