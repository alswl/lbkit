"""Report availability of post-turn monitoring without disturbing foreground wait."""

from logbook_cli import observation
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services import run_ownership
from logbook_cli.services.common import Result, load


def snapshot(doc):
    if not doc.markdown_authority:
        raise LbError("async monitoring requires a managed Run", EXIT_REFUSED)
    value, version = observation.read(doc)
    return value or {}, version


def report(value, version, *, reason, code=0):
    listener = value.get("listener")
    return Result(
        {
            "state": "stopped",
            "reason": reason,
            "generation": None,
            "capability": None,
            "capability_gaps": {
                "native_tui_queue": ["original_server_identity", "atomic_input_safety"],
                "native_orca_mail": ["run_coordinator_authority", "atomic_input_safety"],
                "event_source": ["durable_replay"],
            },
            "unresolved_event_count": sum(
                event["handling"] != "resolved" for event in value.get("events", [])
            ),
            # No post-turn transport was admitted. Foreground Answers use their
            # own delivery records and must still be reconciled independently.
            "unknown_delivery_count": 0,
            "pending_answer_count": sum(
                answer["status"] in {"unknown", "submitted"}
                for answer in value.get("answers", [])
            ),
            "foreground_listener_recorded": (
                isinstance(listener, dict) and listener.get("status") == "active"
            ),
            "version_token": version,
        },
        code=code,
        text=f"Post-turn monitoring: stopped ({reason})\n",
    )


def status(root, log):
    doc = load(root, log, load_dependencies=False)
    value, version = snapshot(doc)
    return report(value, version, reason="capability_unavailable")


def lifecycle(root, log, token, action):
    doc = load(root, log, load_dependencies=False)
    value, version = snapshot(doc)
    if token != version:
        return report(value, version, reason="version_conflict", code=EXIT_REFUSED)
    run_ownership.require_document_coordinator(doc)
    # The live coordinator check can take time. Do not report a successful
    # idempotent stop against a monitoring snapshot that changed during it.
    value, version = snapshot(doc)
    if token != version:
        return report(value, version, reason="version_conflict", code=EXIT_REFUSED)
    if action == "stop":
        return report(value, version, reason="already_stopped")
    if not value.get("targets"):
        return report(value, version, reason="no_targets", code=EXIT_REFUSED)
    if action == "resume":
        return report(value, version, reason="not_started", code=EXIT_REFUSED)
    # A successful native smoke send is insufficient to enable unattended
    # delivery. None of the current transports establishes the required gate.
    return report(value, version, reason="capability_unavailable", code=EXIT_REFUSED)
