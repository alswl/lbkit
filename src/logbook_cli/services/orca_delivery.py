"""Publish operation-bound Orca notifications without exposing task instructions."""

import json
import math
import os
import shutil
import stat
import subprocess
import time
import uuid

from logbook_cli import execution, unified
from logbook_cli.adapters import orca
from logbook_cli.bootstrap import cli_identity
from logbook_cli.document import EXIT_REFUSED, EXIT_USAGE, LbError
from logbook_cli.repository import read_document, require_synced
from logbook_cli.services import (
    captain_handoff,
    dependencies,
    orca_claim,
    orca_ownership,
    readiness,
    run_ownership,
    task_coordination,
    transport,
)
from logbook_cli.services.common import Result
from logbook_cli.storage import WriterBusy


def send_notification(
    doc, task_id, binding, operation_id, request, token,
    expected_observation, first_start, dry_run, source,
):
    executable = shutil.which(orca.configured_executable(doc.root))
    if executable is None or not os.path.isabs(executable):
        raise LbError("official Orca executable unavailable", EXIT_REFUSED)
    with run_ownership.transport_fence(doc, dry_run=dry_run):
        current, task = require_synced(doc.root, str(doc.path), task_id)
        path, run = unified.locate(doc.root, doc.path, required=True)
        if (
            current.data != doc.data
            or dependencies.effective(current) != dependencies.effective(doc)
            or unified.section_token(run, "execution") != token
        ):
            raise LbError("Run changed before Orca notification", EXIT_REFUSED)
        run_ownership.require_coordinator(run)
        evidence = orca.inspect(binding, executable)
        if unified.digest(evidence) != expected_observation:
            raise LbError("Orca observation changed before notification", EXIT_REFUSED)
        context = binding["work_context"]
        if first_start:
            readiness.require_ready(current, run, task_id, binding["subject"]["subject_id"])
            launcher = context.get("cli_launcher")
            task_coordination.validate_cli_launcher(launcher)
            read = task_coordination.launcher_reader(
                launcher, context["working_directory"], False, None
            )
            sender = cli_identity()
            try:
                recipient = task_coordination.read_identity(read)
            except (OSError, subprocess.SubprocessError) as exc:
                raise LbError("Orca recipient launcher could not report its build identity", EXIT_REFUSED) from exc
            if not sender.implementation or sender != recipient:
                raise transport.BuildRefusal(sender, recipient)
            transport.verify_skills_with_reader(
                transport.execution_skill_scope(current, task, binding), read
            )
        orca.worktree_selector(executable, binding)
        with unified.retry_writer(doc.root, doc.path, dry_run):
            fresh, _ = require_synced(doc.root, str(doc.path), task_id)
            path, run = unified.locate(doc.root, doc.path, required=True)
            if (
                fresh.data != current.data
                or dependencies.effective(fresh) != dependencies.effective(current)
                or unified.section_token(run, "execution") != token
            ):
                raise LbError("Run changed after Orca notification checks", EXIT_REFUSED)
            run_ownership.require_coordinator(run)
            with orca_ownership.reserve(doc, run, task_id, binding, dry_run=dry_run):
                if dry_run:
                    return Result({"dry_run": True, "record_saved": False})
                operations = run["execution"]["operations"]
                notice = str(uuid.uuid4())
                directory = receipt_dir(notice, create=True)
                intent = {
                    "id": operation_id, "request": request, "outcome": "unknown",
                    "receipt": None, "provenance": "adapter",
                    "dispatch_sequence": execution.next_dispatch_sequence(operations.values()),
                    "binding_evidence": transport.verified_binding_evidence(binding),
                    "notification": {"notice": notice},
                    "claim": orca_claim.initial(source),
                }
                operations[operation_id] = intent
                unified.publish_run(doc.root, path, run)
                recovery_index = transport.record_delivery(current, operation_id)

        orca.notification(
            executable, binding, notice, directory,
            lambda origin: captain_handoff.save(directory, origin, "origin"),
        )
        receipt = persisted_receipt(notice)
        with unified.retry_writer(doc.root, doc.path):
            path, run = unified.locate(doc.root, doc.path, required=True)
            operations = run["execution"]["operations"]
            saved = operations.get(operation_id)
            if saved == intent:
                saved = operations[operation_id] = {
                    **intent, "outcome": "submitted", "receipt": receipt,
                }
                unified.publish_run(doc.root, path, run)
            elif (
                not saved or saved.get("request") != intent["request"]
                or saved.get("notification") != intent["notification"]
                or any(
                    (saved.get("receipt") or {}).get(key) != receipt[key]
                    for key in ("message_id", "sender_handle", "notice")
                )
            ):
                raise LbError("Orca intent changed; reconcile without resend", EXIT_REFUSED)
            token = unified.section_token(run, "execution")
        transport.clear_recorded_delivery(recovery_index)
        return Result({"operation": saved, "record_saved": True, "version_token": token})


def receipt_dir(notice, *, create=False):
    try:
        if str(uuid.UUID(notice)) != notice:
            raise ValueError
    except (TypeError, ValueError, AttributeError) as exc:
        raise LbError("invalid Orca notice identity", EXIT_REFUSED) from exc
    directory = captain_handoff.authority(create=create) / ("orca-notice-" + notice)
    if create:
        directory.mkdir(mode=0o700)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise LbError("unsafe Orca notice receipt directory", EXIT_REFUSED)
    return directory


def persisted_receipt(notice):
    try:
        directory = receipt_dir(notice)
        origin = json.loads(captain_handoff.trusted_file(directory / "origin"))
        return orca.notification_receipt(notice, directory, origin)
    except (OSError, ValueError) as exc:
        raise LbError("Orca notification outcome unknown; do not resend", EXIT_REFUSED) from exc


def read_resume_receipt(directory, notice):
    """Read back a receipt without changing state or attempting another send."""
    try:
        origin = json.loads(captain_handoff.trusted_file(directory / "origin"))
        return {"state": "submitted", "receipt": orca.notification_receipt(notice, directory, origin)}
    except (KeyError, LbError, OSError, TypeError, ValueError):
        return {"state": "unknown"}


def resume_receipts(notice):
    try:
        directory = receipt_dir(notice)
    except (LbError, OSError):
        return {}
    return {
        phase: read_resume_receipt(directory / ("resume-" + phase), notice)
        for phase in ("started", "result")
        if (directory / ("resume-" + phase)).is_dir()
    }


def resume_cleanup(notice):
    return {
        phase: value.get("receipt", {}).get("sender_cleanup", "unverified")
        for phase, value in resume_receipts(notice).items()
    }


def wait_notification(root, log, operation_id, token, timeout, dry_run, *, business=None):
    """Recover only exact transport receipts, without querying recipient mail."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise LbError("timeout must be finite and positive", EXIT_USAGE)
    doc = read_document(root, log, load_dependencies=False)
    deadline = time.monotonic() + timeout
    selected_request = None
    while True:
        _, run = unified.locate(doc.root, doc.path, required=True)
        run_ownership.require_coordinator(run)
        current_token = unified.section_token(run, "execution")
        if selected_request is None and current_token != token:
            raise LbError("execution version conflict; reread Run", EXIT_REFUSED)
        operation = run["execution"]["operations"].get(operation_id)
        if not operation or "notification" not in operation:
            raise LbError("Orca notification operation not found", EXIT_REFUSED)
        request = operation["request"]
        if selected_request is not None and request != selected_request:
            raise LbError("Orca operation changed during wait", EXIT_REFUSED)
        selected_request = request
        if operation["outcome"] == "unknown" and not dry_run:
            try:
                receipt = persisted_receipt(operation["notification"]["notice"])
            except LbError:
                pass
            else:
                try:
                    run, operation = recover_receipt(doc, operation_id, operation, receipt)
                except WriterBusy:
                    pass
                else:
                    current_token = unified.section_token(run, "execution")
        outcome = orca_claim.status(operation)
        if business:
            try:
                orca_claim.current_binding(run, operation, request["session_id"])
            except LbError:
                outcome = "binding_revoked"
        result = {
            "operation": operation, "version_token": current_token,
            "business_status": outcome, "dry_run": dry_run,
            "resume_cleanup": resume_cleanup(operation["notification"]["notice"]),
            "resume_receipts": resume_receipts(operation["notification"]["notice"]),
        }
        if (
            dry_run or outcome in {"result", "not_submitted", "binding_revoked"}
            or (outcome == "started" and business != "result")
            or (not business and outcome == "awaiting_claim")
        ):
            return Result(result)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return Result({**result, "reason": "timeout"})
        time.sleep(min(remaining, 0.2))


def recover_receipt(doc, operation_id, expected, receipt):
    with unified.writer(doc.root, doc.path):
        path, run = unified.locate(doc.root, doc.path, required=True)
        run_ownership.require_coordinator(run)
        operations = run["execution"]["operations"]
        current = operations.get(operation_id)
        if not current or any(
            current.get(key) != expected.get(key) for key in ("request", "notification")
        ):
            raise LbError("Orca operation changed before receipt recovery", EXIT_REFUSED)
        if current == expected:
            current = operations[operation_id] = {
                **current, "outcome": "submitted", "receipt": receipt,
            }
            unified.publish_run(doc.root, path, run)
        return run, current
