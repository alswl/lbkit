"""Resume the original Orca conversation after a verified challenge reply."""

import json
import re
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path

from logbook_cli import unified
from logbook_cli.adapters import orca
from logbook_cli.document import LbError
from logbook_cli.repository import read_document
from logbook_cli.services import (
    captain_handoff,
    orca_claim,
    orca_delivery,
    orca_peer,
    run_ownership,
)
from logbook_cli.storage import WriterBusy

TIMEOUT = 180


def schedule(root, log, notice, ticket_digest):
    # Load the same checkout even when lb was invoked through bin/lb.
    source = Path(__file__).resolve().parents[2]
    entry = (
        "import sys; sys.path.insert(0, sys.argv.pop(1)); "
        "from logbook_cli.services.orca_resume import watch; watch(*sys.argv[1:])"
    )
    subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", entry, str(source), str(root), str(log),
         notice, ticket_digest],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def matching_reply(snapshot, ticket, session):
    if snapshot["state"] != "done":
        return False
    prepared = ticket["prepared"]
    baseline = (
        prepared["baseline"] if ticket["kind"] == "started"
        else prepared["result_preparation"]["baseline"]
    )
    messages = [
        text for entry in snapshot["entries"]
        if entry.get("kind") in {"message", "text", "assistant"}
        and isinstance(text := entry.get("text"), str)
        and sha256(text.encode()).hexdigest() == ticket["reply_sha256"]
    ]
    if len(messages) != 1:
        return False
    try:
        orca_claim.require_reply(snapshot, baseline, session, messages[0])
    except LbError:
        return False
    return True


def current(run, doc, ticket, notice):
    if ticket["run_id"] != run["identity"]["run_id"] or ticket["log"] != str(doc.path):
        return None
    operation = orca_claim.notice_operation(run, notice, ticket["message_id"])
    if unified.digest(operation) != ticket["operation_sha256"]:
        return None
    if not orca_peer.live_anchor(ticket["peer"]):
        return None
    return orca_claim.current_binding(run, operation, operation["request"]["session_id"])


def wake(doc, directory, ticket, notice, executable, binding):
    with run_ownership.transport_fence(doc):
        orca.inspect(binding, executable)
        if not matching_reply(orca.transcript(binding, executable), ticket, binding["session_id"]):
            return False
        with unified.writer(doc.root, doc.path):
            _, run = unified.locate(doc.root, doc.path, required=True)
            if current(run, doc, ticket, notice) != binding:
                return True
            delivery = directory / ("resume-" + ticket["kind"])
            try:
                delivery.mkdir(mode=0o700)
            except FileExistsError:
                return True
            # The directory is an irrevocable send intent. Unknown never re-sends.
            captain_handoff.sync_registry(directory)
        orca.notification(
            executable, binding, notice, delivery,
            lambda origin: captain_handoff.save(delivery, origin, "origin"),
            resume=True,
        )
        origin = json.loads(captain_handoff.trusted_file(delivery / "origin"))
        receipt = orca.notification_receipt(notice, delivery, origin)
        captain_handoff.save(delivery, receipt, "submitted")
        return True


def watch(root, log, notice, ticket_digest):
    if not re.fullmatch(r"[a-f0-9]{64}", ticket_digest):
        return
    try:
        directory = orca_delivery.receipt_dir(notice)
        ticket = json.loads(captain_handoff.trusted_file(directory / ("challenge-" + ticket_digest)))
        doc = read_document(root, log, load_dependencies=False)
        executable = orca.configured_executable(doc.root)
        deadline = time.monotonic() + TIMEOUT
        while time.monotonic() < deadline:
            _, run = unified.locate(doc.root, doc.path, required=True)
            binding = current(run, doc, ticket, notice)
            if binding is None:
                return
            try:
                snapshot = orca.transcript(binding, executable)
            except LbError:
                snapshot = None
            if snapshot is not None and matching_reply(snapshot, ticket, binding["session_id"]):
                try:
                    if wake(doc, directory, ticket, notice, executable, binding):
                        return
                except WriterBusy:
                    pass
            time.sleep(0.5)
    except (KeyError, LbError, OSError, TypeError, ValueError):
        # Missing or ambiguous evidence never causes delivery.
        return
