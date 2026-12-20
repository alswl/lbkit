"""Validate a caller-retained failure summary without exposing raw diagnostics."""

import json
import re

from logbook_cli import state
from logbook_cli.document import EXIT_REFUSED, EXIT_USAGE, LbError, safe_path

STEPS = {
    "task artifact",
    "log sync-state",
    "task result-source",
    "task complete",
    "task record-result",
    "task accept",
}
FAILURES = {
    "version_conflict",
    "authorization_required",
    "unknown_delivery",
    "identity_gap",
    "refused",
    "read_failed",
    "sync_failed",
    "write_failed",
    "invalid_input",
}


def validate(receipt, scope):
    if not isinstance(receipt, dict) or set(receipt) != {
        "scope",
        "step",
        "failure",
        "source",
    }:
        raise LbError("invalid receipt fields", EXIT_USAGE)
    target = receipt["scope"]
    if not isinstance(target, dict) or any(
        k not in target or target[k] != v for k, v in scope.items()
    ):
        raise LbError("receipt belongs to another result", EXIT_REFUSED)
    if set(target) - set(scope) - {"version_ref", "binding_id", "criteria_digest"}:
        raise LbError("invalid receipt scope", EXIT_USAGE)
    if any(
        not isinstance(target[k], str)
        or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", target[k])
        for k in set(target) - set(scope)
    ):
        raise LbError("invalid receipt reference", EXIT_USAGE)
    if (
        not all(isinstance(receipt[k], str) for k in ("step", "source", "failure"))
        or receipt["step"] not in STEPS
        or receipt["source"] != "lb"
        or receipt["failure"] not in FAILURES
    ):
        raise LbError("invalid failure receipt", EXIT_USAGE)
    return receipt


def read_failure(doc, file, scope):
    if file is None:
        return None
    path = safe_path(doc.root, file, field="--receipt-file")
    raw = state.read_regular(doc.root, path, limit=65536)
    try:
        if len(raw) > 65536:
            raise ValueError
        value = json.loads(raw, object_pairs_hook=state.unique_object)
    except (ValueError, RecursionError) as exc:
        raise LbError("invalid receipt JSON", EXIT_USAGE) from exc
    return validate(value, scope)
