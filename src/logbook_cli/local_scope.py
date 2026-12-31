"""Explicit single-user local takeover. No implicit upgrade of old records."""

from datetime import datetime
from pathlib import Path

from logbook_cli.execution_facts import fields, refuse, text


def validate(scope):
    shape = "task_ids repository directory operations expires_at"
    if isinstance(scope, dict) and "identity" in scope:
        shape += " identity"
        identity = scope["identity"]
        fields(identity, "worktree repository")
        for stat in identity.values():
            fields(stat, "device inode")
            if any(type(n) is not int or n < 0 for n in stat.values()):
                refuse("invalid local worktree identity")
    fields(scope, shape)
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


def physical_identity(doc, task, scope):
    from logbook_cli.services.skill_capabilities import (
        approved_execution_directory,
        execution_definitions,
        workdirs,
    )

    registered = {
        row["path"]
        for group in workdirs(doc)
        if (group["machine_name"] or "local") == "local"
        for row in group["paths"]
        if Path(row["path"]).name == scope["repository"]
    }
    # Sibling linked worktrees need an explicit, unambiguous repository root.
    ref = scope["repository"]
    if not any(
        p.name == ref
        for p in (Path(scope["directory"]), *Path(scope["directory"]).parents)
    ):
        if len(registered) != 1:
            refuse("register a unique local repository for this linked worktree")
        ref = next(iter(registered))
    directory, repository = approved_execution_directory(
        doc,
        task,
        {
            "machine": "local",
            "work_context": {
                "working_directory": scope["directory"],
                "repository_ref": ref,
            },
        },
    )
    return execution_definitions(directory, repository, [])["identity"]


def pin(doc, scope):
    from logbook_cli.task_identity import lookup

    if not doc.markdown_authority:
        refuse("local takeover requires a managed Run")
    validate(scope)
    for task_id in scope["task_ids"]:
        task, _, _ = lookup(doc, task_id)
        if task.human or task.repositories != [scope["repository"]]:
            refuse("local scope does not match the task repository")
        identity = physical_identity(doc, task, scope)
        if scope.setdefault("identity", identity) != identity:
            refuse("local worktree identity changed")
