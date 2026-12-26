"""Task machine facts in the existing document state, with readable projections."""

import re
import uuid

from logbook_cli import records
from logbook_cli.document import EXIT_REFUSED, EXIT_USAGE, LbError
from logbook_cli.models import Field

_BASIS_PREFIX = "[task-sha256:"
_DISPOSITIONS = {"cancelled", "human-cancelled", "not-applicable"}


def readable_resolution(value):
    """Project a structured decision to the fields visible in Markdown."""
    return {
        "task": value["task"],
        "as": value["as"],
        **{
            field: value[field].replace("<", "&lt;").replace(">", "&gt;")
            for field in ("decision", "note")
        },
    }


def parse_readable_resolution(text, *, legacy_basis=None):
    """Only a verified legacy record may supply a missing Markdown basis."""
    basis = legacy_basis
    if basis is None:
        text, _, suffix = text.rpartition(" " + _BASIS_PREFIX)
        if not re.fullmatch(r"[0-9a-f]{64}\]", suffix):
            return None
        basis = suffix[:-1]
    if _BASIS_PREFIX in text:
        return None
    disposition, _, fields = text.partition(": ")
    decision, _, note = fields.partition(" — ")
    if disposition not in _DISPOSITIONS or not decision.strip() or not note.strip():
        return None
    return {"task": basis, "as": disposition, "decision": decision, "note": note}


def resolution_text(value, *, bound=False):
    fields = readable_resolution(value)
    text = f"{fields['as']}: {fields['decision']} — {fields['note']}"
    if bound:
        text += f" {_BASIS_PREFIX}{fields['task']}]"
        if parse_readable_resolution(text) != fields:
            raise LbError(
                "ambiguous Resolution: avoid the ' — ' separator in the decision "
                "and the reserved [task-sha256: marker in either field",
                EXIT_USAGE,
            )
    return text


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
        and value.get("as") in _DISPOSITIONS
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
        valid = (
            valid_resolution(value, task)
            and len(annotations) == 1
            and (
                annotations[0] == resolution_text(value)
                or parse_readable_resolution(annotations[0])
                == readable_resolution(value)
            )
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
            if doc.markdown_authority:
                # Resolution and Resume already live in their authoritative document.
                continue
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


def _retained_resolutions(groups):
    """Conflicting or malformed evidence disqualifies that ID in every source."""
    resolutions = {}
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("task", {}), dict):
            return {}
        for key, row in group.get("task", {}).items():
            if not isinstance(row, dict) or row.get("id", key) != key:
                resolutions[key] = None
            elif "resolution" in row:
                value = row["resolution"]
                if not isinstance(value, dict) or resolutions.get(key, value) != value:
                    resolutions[key] = None
                else:
                    resolutions[key] = value
    return {key: value for key, value in resolutions.items() if value is not None}


def hydrate_readable(doc, groups):
    """Recover only a matching original disposition from retained legacy records."""
    from logbook_cli.task_identity import bindings

    resolutions = _retained_resolutions(groups)
    if not resolutions:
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
        and _BASIS_PREFIX not in values[0]
        and any(
            valid_retained_resolution(value, task)
            and values == [resolution_text(value)]
            for value in resolutions.values()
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
        if len(annotations) != 1 or _BASIS_PREFIX in annotations[0]:
            continue
        value = resolutions.get(key)
        if not valid_retained_resolution(value, task):
            continue
        expected = readable_resolution(value)
        if (
            parse_readable_resolution(annotations[0], legacy_basis=expected["task"])
            == expected
        ):
            task.resolution = expected
            task.resolution_error = False


def valid_retained_resolution(value, task):
    return valid_resolution(value, task) and all(
        isinstance(value[field], str)
        and value[field].strip()
        and not any(c in value[field] for c in "\r\n")
        for field in ("actor", "source")
        if field in value
    )
