"""Explicit single-user local takeover. No implicit upgrade of old records."""

from datetime import datetime
from pathlib import Path

from logbook_cli.execution_facts import fields, refuse, text


def validate(scope):
    fields(scope, "task_ids repository directory operations expires_at")
    for key in ("task_ids", "operations"):
        items = scope[key]
        if not isinstance(items, list) or not items:
            refuse("local scope requires non-empty lists")
        for value in items:
            text(value)
        if len(set(items)) != len(items):
            refuse("duplicate local scope item")
    if set(scope["operations"]) - {"read", "edit"}:
        refuse("local takeover only covers read and edit")
    text(scope["repository"])
    text(scope["directory"])
    path = Path(scope["directory"])
    if (
        not path.is_absolute()
        or path == path.parent
        or ".." in path.parts
        or str(path) != scope["directory"]
    ):
        refuse("local scope requires an absolute worktree path")
    text(scope["expires_at"])
    try:
        if datetime.fromisoformat(scope["expires_at"]).tzinfo is None:
            raise ValueError
    except ValueError:
        refuse("local scope requires an expiry with timezone")


def current(projection, captain, task_id, operation, now):
    takeover = projection.get("takeover") or {}
    scope = takeover.get("local_scope")
    if (
        not scope
        or takeover["origin"] != "explicit"
        or not projection["restricted"]
        or projection["release"]
        or projection["reported_owner"] != captain
        or projection["unresolved_operations"]
        or task_id not in scope["task_ids"]
        or operation not in scope["operations"]
        or datetime.fromisoformat(scope["expires_at"]) <= now
    ):
        return None
    return scope


def revoked(journal, repository, operation):
    """Respect withdrawals of the same capability, including historical grants."""
    withdrawn = {
        row["event"]["grant_id"] for row in journal if row["event"]["kind"] == "revoke"
    }
    return any(
        event["kind"] == "grant"
        and event["id"] in withdrawn
        and repository in event["repositories"]
        and operation in event["operations"]
        for event in (row["event"] for row in journal)
    )
