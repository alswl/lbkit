"""Serialize Orca session ownership across Runs for one local operator."""

import json
from contextlib import contextmanager
from pathlib import Path

from logbook_cli import unified
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services import captain_handoff


def session_key(binding):
    return binding["runtime_locator"]["environment"], binding["session_id"]


def active_binding(execution, task_id):
    task = execution["tasks"].get(task_id, {})
    return task.get("execution_bindings", {}).get(task.get("current_binding_id"))


def read_owner(base, name):
    try:
        value = json.loads(captain_handoff.trusted_file(base / name))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise LbError("Orca session ownership registry unavailable", EXIT_REFUSED) from exc
    if (
        not isinstance(value, dict)
        or set(value) != {"root", "log", "run_id", "task_id"}
        or any(not isinstance(item, str) or not item for item in value.values())
        or not Path(value["root"]).is_absolute()
        or not Path(value["log"]).is_relative_to(Path(value["root"]))
    ):
        raise LbError("invalid Orca session ownership record", EXIT_REFUSED)
    return value


def check_previous(previous, owner, binding):
    if previous is None or previous == owner:
        return
    root, log = Path(previous["root"]), Path(previous["log"])
    _, run = unified.locate(root, log, required=True)
    if run["identity"]["run_id"] != previous["run_id"]:
        raise LbError("Orca session's previous Run identity is unavailable", EXIT_REFUSED)
    current = active_binding(run["execution"], previous["task_id"])
    if current and current["adapter"] == "orca" and session_key(current) == session_key(binding):
        raise LbError("Orca session already belongs to another Run or Task", EXIT_REFUSED)


@contextmanager
def reserve(doc, run, task_id, binding, *, dry_run, require_existing=False):
    """Index intent before publication and hold a per-session lock through it."""
    owner = {
        "root": str(doc.root),
        "log": str(doc.path),
        "run_id": run["identity"]["run_id"],
        "task_id": task_id,
    }
    key = unified.digest(list(session_key(binding)))
    name = f"orca-owner-{key}.json"
    if dry_run:
        previous = read_owner(captain_handoff.authority(), name)
        if require_existing and previous != owner:
            raise LbError("Orca operation does not hold the session reservation", EXIT_REFUSED)
        check_previous(previous, owner, binding)
        yield
        return
    base = captain_handoff.authority(create=not require_existing)
    with captain_handoff.lock(base, f"orca-owner-{key}.lock"):
        previous = read_owner(base, name)
        if require_existing and previous != owner:
            raise LbError("Orca operation does not hold the session reservation", EXIT_REFUSED)
        check_previous(previous, owner, binding)
        if previous != owner:
            captain_handoff.save(base, owner, name)
        yield
