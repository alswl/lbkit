"""Signed Run coordinator changes and live admission for enrolled Runs."""

import fcntl
import hashlib
import os
import plistlib
import re
import stat
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import UUID

from logbook_cli import records, state, unified
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services import captain_handoff
from logbook_cli.services.common import load

NAMESPACE = "lbkit-run-ownership"
IDENTITY_FIELDS = {
    "machine_id",
    "server",
    "socket",
    "workspace_id",
    "tab_id",
    "pane_id",
    "session_id",
    "runtime",
}


def refuse(message):
    raise LbError(message, EXIT_REFUSED)


def machine_id():
    try:
        if sys.platform == "darwin":
            data = subprocess.run(
                ["/usr/sbin/ioreg", "-ard1", "-c", "IOPlatformExpertDevice"],
                capture_output=True,
                check=True,
                timeout=5,
            ).stdout
            raw = plistlib.loads(data)[0]["IOPlatformUUID"]
        elif sys.platform.startswith("linux"):
            raw = Path("/etc/machine-id").read_text().strip()
        else:
            refuse("Run ownership cannot verify this host platform")
        identifier = UUID(raw)
        if not identifier.int:
            raise ValueError("zero machine ID")
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        plistlib.InvalidFileException,
    ) as exc:
        raise LbError(
            "Run ownership cannot verify the local machine ID", EXIT_REFUSED
        ) from exc
    return hashlib.sha256(f"lbkit-run-host:{identifier}".encode()).hexdigest()


def caller(*, expected_machine=None):
    host = machine_id()
    if expected_machine is not None and host != expected_machine:
        refuse("Run coordinator is bound to another machine")
    native = captain_handoff.caller()
    identity = {
        **native,
        "machine_id": host,
        **{
            key: os.environ.get("HERDR_" + key.upper())
            for key in ("workspace_id", "tab_id", "pane_id")
        },
    }
    validate_identity(identity)
    return identity


def validate_identity(identity):
    if (
        not isinstance(identity, dict)
        or set(identity) != IDENTITY_FIELDS
        or any(
            not isinstance(value, str) or not value.strip()
            for value in identity.values()
        )
        or not re.fullmatch(r"[a-f0-9]{64}", identity["machine_id"])
    ):
        raise ValueError("invalid Run coordinator identity")


def validate_history(history):
    if not isinstance(history, list) or not history:
        raise ValueError("invalid Run coordinator history")
    for term, event in enumerate(history, 1):
        if (
            not isinstance(event, dict)
            or set(event) != {"term", "coordinator", "basis", "signature_sha256"}
            or type(event["term"]) is not int
            or event["term"] != term
            or not isinstance(event["basis"], str)
            or not event["basis"].strip()
            or not isinstance(event["signature_sha256"], str)
            or not re.fullmatch(r"[a-f0-9]{64}", event["signature_sha256"])
        ):
            raise ValueError("invalid Run coordinator event")
        validate_identity(event["coordinator"])


def view(execution):
    history = execution.get("coordinator_history", [])
    return {
        "status": "recorded" if history else "unclaimed",
        "current": history[-1] if history else None,
        "history": history,
    }


def require_coordinator(run):
    current = view(run["execution"])["current"]
    if current is None:
        return
    expected = current["coordinator"]
    if caller(expected_machine=expected["machine_id"]) != expected:
        refuse("Caller is not the current native Run coordinator")


def require_document_coordinator(doc):
    if doc.markdown_authority:
        _, run = unified.locate(doc.root, doc.path, required=True)
        require_coordinator(run)


class TransportInFlight(LbError):
    def __init__(self):
        super().__init__("Run transport or ownership change is in flight", EXIT_REFUSED)


@contextmanager
def transport_fence(doc, *, changing_owner=False, dry_run=False):
    """Hold across native send and receipt, even if its journal is reconciled."""
    if dry_run:
        yield
        return
    directory = state.directory(doc.path, doc.root)
    with state.open_directory(doc.root, directory) as directory_fd:
        fd = os.open(
            ".coordinator-transport.lock",
            os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR | os.O_NONBLOCK,
            0o600,
            dir_fd=directory_fd,
        )
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                refuse("Unsafe Run transport fence")
            mode = fcntl.LOCK_EX if changing_owner else fcntl.LOCK_SH
            try:
                fcntl.flock(fd, mode | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise TransportInFlight() from exc
            yield
        finally:
            os.close(fd)


def require_stopped_inbox(run):
    inbox = (run.get("monitoring") or {}).get("inbox", {})
    if inbox.get("state", "stopped") != "stopped":
        refuse("Stop the asynchronous inbox before changing Run coordinator")


def require_quiescent(execution):
    from logbook_cli.services.herdr_pickup import revoked
    from logbook_cli.services.readiness import unsettled_herdr_pickup

    observed = {
        fact["operation_id"]
        for fact in execution["facts"]
        if fact["kind"] == "business-action"
    }
    for operation_id, operation in execution["operations"].items():
        if operation["outcome"] == "unknown":
            refuse("Reconcile unknown delivery before changing Run coordinator")
        if (
            operation["outcome"] == "submitted"
            and operation_id not in observed
            and not revoked(operation)
            and not operation.get("legacy_attempt_ids")
            and operation.get("provenance") != "takeover"
            and operation["request"].get("action") != "self-check"
        ):
            refuse("Reconcile pending business starts before changing Run coordinator")
    if unsettled_herdr_pickup(execution):
        refuse("Reconcile pending Herdr bridge results before changing Run coordinator")


def change(
    root,
    log,
    execution_token,
    basis,
    signature_file,
    dry_run,
    *,
    transfer,
    verify_host=None,
):
    from logbook_cli.services.task_authority import verify

    records.single_line(basis, "basis")
    doc = load(root, log)
    if not doc.markdown_authority:
        refuse("Run ownership requires an initialized Run")
    with (
        transport_fence(doc, changing_owner=True, dry_run=dry_run),
        unified.writer(doc.root, doc.path, dry_run),
        ExitStack() as recovery,
    ):
        path, run = unified.locate(doc.root, doc.path, required=True)
        if state.section(doc.path, doc.root) != run["identity"]["log_path"]:
            refuse("Change coordinator ownership on the main Run Logbook")
        if unified.section_token(run, "execution") != execution_token:
            refuse("execution version conflict; reread context")
        execution = run["execution"]
        history = execution.get("coordinator_history", [])
        if transfer != bool(history):
            refuse(
                "Run must already be claimed to transfer"
                if transfer
                else "Run already claimed"
            )
        monitoring = run.get("monitoring") or {}
        inbox = monitoring.get("inbox", {})
        abandoned = None
        if not transfer and inbox.get("state", "stopped") != "stopped":
            from logbook_cli import observation
            from logbook_cli.services.async_monitoring import stop_blockers

            if (
                inbox["scope"]["coordinator"] is not None
                or inbox["scope"]["run_id"] != run["identity"]["run_id"]
                or inbox.get("wake")
                or stop_blockers(monitoring)
            ):
                refuse("Stop the asynchronous inbox before claiming Run coordination")
            lock_fd = recovery.enter_context(observation.listener_lock(doc))
            if lock_fd is None and inbox["established"]:
                refuse("Abandoned inbox lock identity is unavailable")
            abandoned = {
                "generation": inbox["generation"],
                "digest": unified.digest(inbox),
            }
        else:
            require_stopped_inbox(run)
        require_quiescent(execution)
        if verify_host is not None:
            verify_host()
        recipient = caller()
        if history and history[-1]["coordinator"] == recipient:
            refuse("Transfer requires a different native coordinator")
        event = {"term": len(history) + 1, "coordinator": recipient, "basis": basis}
        message = unified.encode(
            {
                "namespace": NAMESPACE,
                "run_id": run["identity"]["run_id"],
                "execution_version": execution_token,
                "action": "transfer" if transfer else "claim",
                "previous": history[-1] if history else None,
                "event": event,
                **({"abandoned_inbox": abandoned} if abandoned else {}),
            }
        )
        if dry_run:
            return {
                "dry_run": True,
                "signing_payload": message.decode(),
                "version_token": execution_token,
            }
        if not signature_file:
            refuse("An Admiral signature is required for Run ownership changes")
        signature = verify(doc, signature_file, message, namespace=NAMESPACE)
        if caller(expected_machine=recipient["machine_id"]) != recipient:
            refuse("Native coordinator changed during authorization")
        if verify_host is not None:
            verify_host()
        if abandoned:
            from logbook_cli import observation
            from logbook_cli.services.async_monitoring import subscribed_generation
            from logbook_cli.services.monitoring_inbox import finish_lifecycle

            observation.normalize_source_positions(monitoring)
            finish_lifecycle(
                monitoring,
                inbox,
                gap=subscribed_generation(monitoring, inbox) == inbox["generation"],
                state="stopped",
                reason="reconciled_before_claim",
            )
            observation.admit(monitoring, new_work=False, terminal=True)
        execution["coordinator_history"] = [
            *history,
            event | {"signature_sha256": signature},
        ]
        unified.publish(path, run)
        return {
            "run_coordinator": view(execution),
            "version_token": unified.section_token(run, "execution"),
        }
