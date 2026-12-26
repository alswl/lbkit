"""Task machine facts in the existing document state, with readable projections."""

import re
import uuid

from logbook_cli import records
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.models import Field


def resolution_text(value, *, bound=False):
    text = f"{value['as']}: {value['decision']} — {value['note']}"
    text = text.replace("<", "&lt;").replace(">", "&gt;")
    return text + (f" [task-sha256:{value['task']}]" if bound else "")


def valid_resolution(value, task):
    return (
        isinstance(value, dict)
        and set(value)
        in (
            {"task", "as", "decision", "note"},
            {"task", "as", "decision", "note", "actor", "source"},
        )
        and value.get("task") == task.identity
        and isinstance(value.get("as"), str)
        and value.get("as") in {"cancelled", "human-cancelled", "not-applicable"}
        and all(
            isinstance(value.get(k), str)
            and value[k].strip()
            and not any(c in value[k] for c in "\r\n")
            for k in ("decision", "note")
        )
        and (
            value["as"] != "cancelled"
            or all(
                isinstance(value.get(k), str) and value[k].strip()
                for k in ("actor", "source")
            )
        )
        and task.state == "-"
    )


def hydrate(doc):
    from logbook_cli.task_identity import bindings

    try:
        bound = bindings(doc)
    except LbError:
        return  # The shared identity checker reports missing/duplicate/orphan state.
    for task, _, item in bound.values():
        value = item.get("resolution")
        if "resolution" not in item:
            continue
        annotations = [a.value for a in task.annotations if a.kind is Field.RESOLUTION]
        valid = valid_resolution(value, task) and annotations in (
            [resolution_text(value)],
            [resolution_text(value, bound=True)],
        )
        task.resolution = value if valid else None
        task.resolution_error = not valid


def require_current(task, item, *, allow_stale_resolution=False):
    if task.resolution_error and not allow_stale_resolution:
        raise LbError(
            "invalid, conflicting or stale task resolution (INVALID_RESOLUTION). "
            "Restore the verified original text or preserve the old line as Historical "
            "disposition and resolve the current task again.",
            EXIT_REFUSED,
        )
    prior = [a.value for a in task.annotations if a.kind is Field.RESUME]
    if prior and "resume" in item:
        raise LbError(
            "conflicting inline and stored Resume; reconcile explicitly", EXIT_REFUSED
        )
    if (
        (prior and (len(prior) != 1 or prior[0] not in {"pending", "active"}))
        or (
            "resume" in item
            and (
                not isinstance(item["resume"], str)
                or item["resume"] not in {"pending", "active"}
            )
        )
        or ((prior or "resume" in item) and task.state != "!")
    ):
        raise LbError("invalid or stale Resume state", EXIT_REFUSED)


def migrate_inline(doc, mappings):
    """Explicitly move validated legacy annotations, preserving exact originals."""
    from logbook_cli.task_identity import bindings

    known = {t.line: row for t, _, row in bindings(doc).values()}
    lines = list(doc.lines)
    nl = "\r\n" if b"\r\n" in doc.data else "\n"
    for stage in doc.stages:
        for task in stage.tasks:
            item = dict(known.get(task.line, {}))
            require_current(task, item)
            legacy = [
                a
                for a in task.annotations
                if a.kind is Field.RESUME
                or (a.kind is Field.RESOLUTION and "resolution" not in item)
            ]
            if not legacy:
                continue
            if "id" not in item:
                item["id"] = "task-" + uuid.uuid4().hex[:12]
                lines[task.line - 1] = (
                    lines[task.line - 1].rstrip("\r\n")
                    + nl
                    + f"    <!-- lb-task {item['id']} -->"
                    + nl
                )
            mappings.append(
                {
                    "id": item["id"],
                    "from": "inline",
                    "to": "lb/",
                    "fields": [a.kind.value for a in legacy],
                }
            )
            history = {"inline_annotations": [doc.lines[a.line - 1] for a in legacy]}
            for a in legacy:
                if a.kind is Field.RESOLUTION:
                    if task.resolution is None:
                        raise LbError("invalid legacy Resolution", EXIT_REFUSED)
                    item["resolution"] = task.resolution
                    history["resolution"] = task.resolution
                    lines[a.line - 1] = (
                        "    - "
                        + a.label
                        + ": "
                        + resolution_text(task.resolution)
                        + nl
                    )
                else:
                    item["resume"] = a.value
                    lines[a.line - 1] = ""
            item["history"] = [*item.get("history", []), history]
            records.put(doc, "task", item)
    return "".join(lines)


def hydrate_readable(doc, groups):
    """Recover only a matching original disposition from retained legacy records."""
    from logbook_cli.task_identity import bindings

    rows = [
        row["resolution"]
        for group in groups
        for row in group.get("task", {}).values()
        if isinstance(row, dict) and "resolution" in row
    ]
    if not rows:
        return
    pending = [
        task
        for stage in doc.stages
        for task in stage.tasks
        if task.resolution_error
        and len(
            values := [a.value for a in task.annotations if a.kind is Field.RESOLUTION]
        )
        == 1
        and "[task-sha256:" not in values[0]
        and any(
            valid_resolution(value, task) and values == [resolution_text(value)]
            for value in rows
        )
    ]
    if not pending:
        return
    try:
        known = bindings(doc)
    except LbError:
        # Identity diagnostics and write admission retain their own strict checks.
        return
    for key, (task, _, _) in known.items():
        annotations = [a.value for a in task.annotations if a.kind is Field.RESOLUTION]
        # A Markdown basis is self-contained and must never be overridden by history.
        if len(annotations) != 1 or "[task-sha256:" in annotations[0]:
            continue
        candidates = [
            group.get("task", {}).get(key, {}).get("resolution")
            for group in groups
            if "resolution" in group.get("task", {}).get(key, {})
        ]
        if not candidates:
            continue
        if not all(valid_resolution(value, task) for value in candidates):
            continue
        normalized = [
            {field: value[field] for field in ("task", "as", "decision", "note")}
            for value in candidates
        ]
        if any(value != normalized[0] for value in normalized):
            continue
        value = normalized[0]
        readable = re.fullmatch(
            r"(cancelled|human-cancelled|not-applicable): (.+?) — (.+)", annotations[0]
        )
        escaped = {
            field: value[field].replace("<", "&lt;").replace(">", "&gt;")
            for field in ("decision", "note")
        }
        if (
            annotations == [resolution_text(value)]
            and readable
            and (readable[1], readable[2], readable[3])
            == (value["as"], escaped["decision"], escaped["note"])
        ):
            task.resolution = {
                **value,
                **escaped,
            }
            task.resolution_error = False
