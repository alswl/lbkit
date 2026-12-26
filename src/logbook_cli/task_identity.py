"""Stable task identities and acceptance snapshots, independent of line numbers."""

from __future__ import annotations

import hashlib
import json

from logbook_cli import records
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.models import Field

TASK_STATES = {
    "pending": " ",
    "active": "/",
    "submitted": "/",
    "accepted": "x",
    "cancelled": "-",
}
LEGACY_REFERENCES = {"depends_on", "owner", "parent", "parent_id"}


def criteria(task):
    fields = [
        (a.kind.value, a.value)
        for a in task.annotations
        if a.kind in {Field.ACCEPTANCE, Field.SOURCE, Field.SKILLS}
    ]
    return hashlib.sha256(
        json.dumps([task.text, fields], ensure_ascii=False).encode()
    ).hexdigest()


def bindings(doc):
    result = {}
    tasks = [t for s in doc.stages for t in s.tasks]
    for index, item in records.read(doc, "task"):
        owners = [
            t
            for t in tasks
            if t.line <= index
            and all(
                not line.strip() or line.startswith((" ", "\t"))
                for line in doc.lines[t.line : index + 1]
            )
        ]
        if (
            len(owners) != 1
            or not isinstance(item.get("id"), str)
            or not item["id"].strip()
        ):
            raise LbError("orphaned or invalid task identity", EXIT_REFUSED)
        if item["id"] in result or any(
            v[0].line == owners[0].line for v in result.values()
        ):
            raise LbError("duplicate task identity", EXIT_REFUSED)
        if doc.markdown_authority and item["id"] in doc.metadata.get("task-archive", {}):
            raise LbError(
                f"archived Task ID cannot be reused: {item['id']} at line {owners[0].line}",
                EXIT_REFUSED,
            )
        if "status" in item and item["status"] not in TASK_STATES:
            raise LbError("invalid task lifecycle", EXIT_REFUSED)
        result[item["id"]] = (owners[0], index, item)
    return result


def lookup(doc, identity):
    item = bindings(doc).get(identity)
    if item is None:
        raise LbError("unknown task ID; use task list or task identify", EXIT_REFUSED)
    return item


def snapshot(task, item, doc=None, *, read_only=False):
    from logbook_cli.task_records import require_current

    require_current(
        task, item,
        allow_stale_resolution=read_only and bool(doc and doc.markdown_authority),
    )
    submission = item.get("submission")
    return {
        **item,
        "status": task.effective_state
        if task.effective_state in {"blocked", "pause"}
        else item.get("status", task.effective_state),
        "depends_on": task_dependencies(doc, task, item),
        "line": task.line,
        "stage": task.stage,
        "text": task.text,
        "human": task.human,
        "blocked": any(a.kind is Field.BLOCKER for a in task.annotations),
        "consistent": "status" not in item or TASK_STATES[item["status"]] == task.state,
        "evidence_applicable": bool(
            submission and submission.get("criteria_digest") == criteria(task)
        ),
    }


def replace(doc, index, item):
    records.put(doc, "task", item)
    return doc.text


def acceptance_issues(doc):
    """Detect stale recorded acceptance without rewriting human task content."""
    from logbook_cli.task_records import require_current

    issues = []
    known = bindings(doc)
    by_line = {task.line: item for task, _, item in known.values()}
    for stage in doc.stages:
        for task in stage.tasks:
            require_current(
                task, by_line.get(task.line, {}),
                allow_stale_resolution=doc.markdown_authority,
            )
            if task.resolution_error:
                issues.append(
                    f"line {task.line}: INVALID_RESOLUTION basis is missing, stale or conflicting"
                )
    for identity, (task, _, item) in known.items():
        view = snapshot(task, item, doc, read_only=True)
        if not view["consistent"]:
            issues.append(identity + ": checkbox and lifecycle disagree")
        elif (
            (
                item.get("status") == "accepted"
                or (task.effective_state == "done" and item.get("acceptance"))
            )
            and item.get("submission")
            and (
                not view["evidence_applicable"]
                or item.get("acceptance", {}).get("candidate")
                != item["submission"].get("candidate")
            )
        ):
            issues.append(identity + ": accepted evidence no longer applies")
    return issues


def dependencies(task, item=None):
    current = [
        value.strip()
        for a in task.annotations
        if a.kind is Field.DEPENDS
        for value in a.value.split(",")
        if value.strip()
    ]
    if item is None or "depends_on" not in item:
        return current
    legacy = item["depends_on"]
    if not isinstance(legacy, list) or any(
        not isinstance(value, str) or not value.strip() for value in legacy
    ):
        raise LbError("invalid legacy dependencies", EXIT_REFUSED)
    if current and current != legacy:
        raise LbError("conflicting legacy dependencies", EXIT_REFUSED)
    return current or legacy


def task_dependencies(doc, task, item=None):
    graph = getattr(doc, "task_dependency_graph", None)
    if graph is None:
        return dependencies(task, item)
    task_id = item.get("id") if item else task.identity
    if task_id is None:
        return []
    return graph.get(task_id, [])


def require_migrated_references(item):
    if LEGACY_REFERENCES.intersection(item):
        raise LbError(
            "legacy task references require explicit task migrate before this write",
            EXIT_REFUSED,
        )
