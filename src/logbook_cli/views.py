"""Read-only human and machine views of a parsed logbook."""

from __future__ import annotations

from logbook_cli.document import (
    Document,
    context,
    stage_state,
    summary_derived,
    summary_lines,
)
from logbook_cli.models import Stage, StageStatus, Task, derive_stage_status


def _checklist(tasks: list[Task]) -> dict[str, int | None]:
    done = sum(t.state == "x" for t in tasks)
    total = len(tasks)
    return {
        "done": done,
        "total": total,
        "skipped": sum(t.state == "-" for t in tasks),
        "completion_percent": (200 * done + total) // (2 * total) if total else None,
        "human_pending": sum(t.human and not t.settled for t in tasks),
    }


def _stage_snapshot(stage: Stage) -> dict:
    checklist = _checklist(stage.tasks)
    return {
        "title": stage.title,
        "line": stage.line,
        "emoji": stage.emoji,
        "derived_emoji": stage_state(stage),
        "delivery": stage.is_delivery,
        "placeholder_reason": stage.placeholder_reason,
        "checklist": checklist if stage.is_delivery else None,
        "tasks": {
            "todo": sum(t.state == " " for t in stage.tasks),
            "doing": sum(t.state == "/" for t in stage.tasks),
            "done": checklist["done"],
            "skipped": checklist["skipped"],
            "human_pending": checklist["human_pending"],
        },
    }


def state_snapshot(doc: Document) -> dict:
    from logbook_cli.lifecycle import compact, current_status, get
    from logbook_cli.task_identity import acceptance_issues

    lifecycle = get(doc)
    delivery = {s.title: derive_stage_status(s) for s in doc.stages if s.is_delivery}
    records = summary_lines(doc)
    stage, awaiting_human, _ = current_status(doc, lifecycle["value"])
    generated = compact(doc)
    return {
        "sync_status": doc.sync_status,
        "path": str(doc.path.relative_to(doc.root)),
        "version_token": doc.token,
        "summary": generated[2:] if lifecycle["managed"] else summary_derived(doc),
        "lifecycle": lifecycle,
        "generated_status": generated,
        "checklist": _checklist(
            [t for s in doc.stages if s.is_delivery for t in s.tasks]
        ),
        "current_stage": {"title": stage.title, "line": stage.line} if stage else None,
        "awaiting_human": awaiting_human,
        "actionable": lifecycle["value"]
        not in {"draft", "ready", "paused", "completed", "terminated"}
        and not doc.preflight,
        "inconsistencies": (
            ["completed lifecycle has unfinished or empty checklist"]
            if lifecycle["value"] == "completed"
            and (
                not delivery
                or any(
                    not t.settled for s in doc.stages if s.is_delivery for t in s.tasks
                )
            )
            else []
        )
        + acceptance_issues(doc),
        "overall": {
            "delivery_stages": len(delivery),
            "done": sum(1 for v in delivery.values() if v is StageStatus.SETTLED),
            "in_flight": sum(
                1 for v in delivery.values() if v is StageStatus.IN_PROGRESS
            ),
            "not_started": sum(
                1 for v in delivery.values() if v is StageStatus.NOT_STARTED
            ),
            "preflight_clear": not doc.preflight,
        },
        "preflight_blockers": doc.preflight,
        "next_task": None
        if lifecycle["value"] in {"paused", "completed", "terminated"}
        else context(doc, no_link_content=True)["next_task"],
        "stages": [_stage_snapshot(s) for s in doc.stages],
        "page_status_lines": [
            {"line": r["line"], "owned": r["owned"]} for r in records
        ],
    }


def task_rows(
    doc: Document,
    *,
    stage: str | None = None,
    state: str | None = None,
    human: bool = False,
) -> list[dict]:
    """Return schedulable tasks with stable source locations."""
    from logbook_cli.task_identity import bindings, snapshot

    managed = {t.line: snapshot(t, item, doc, read_only=True) for t, _, item in bindings(doc).values()}
    path = str(doc.path.relative_to(doc.root))
    return [
        {
            "path": path,
            "id": managed.get(task.line, {}).get("id"),
            "lifecycle": managed.get(task.line),
            "stage": section.title,
            "line": task.line,
            "state": task.state,
            "status": task.effective_state,
            "text": task.text,
            "human": task.human,
            "settled": task.settled,
            "resolution": task.resolution,
            "repositories": task.repositories,
            "preflight": task.preflight_blocker,
        }
        for section in doc.stages
        if section.is_delivery and (stage is None or section.title == stage)
        for task in section.tasks
        if (state is None or task.state == state) and (not human or task.human)
    ]


def query_tasks(doc: Document, *, preview: bool = False) -> list[dict]:
    """Locate delivery rows from this Markdown image, without opening links."""
    from logbook_cli.document import LbError
    from logbook_cli.task_identity import bindings, criteria

    path = doc.path.relative_to(doc.root).as_posix()
    try:
        identities = {task.line: key for key, (task, _, _) in bindings(doc).items()}
    except LbError as exc:
        # Never guess which occurrence owns a record after a failed join.
        identities = {}
        gap = (
            "duplicate_identity"
            if exc.message == "duplicate task identity"
            else "invalid_identity"
        )
    else:
        gap = "missing_identity"
    return [
        {
            "id": identities.get(task.line),
            "identity_gap": None if task.line in identities else gap,
            "locator": {
                "path": path,
                "line": task.line,
                "kind": "preview" if preview else "current",
            },
            "stage": stage.title,
            "state": task.state,
            "status": task.effective_state,
            "human": task.human,
            "criteria_digest": criteria(task),
        }
        for stage in doc.stages
        if stage.is_delivery
        for task in stage.tasks
    ]


def query_sources(doc: Document) -> list[dict]:
    """The projection can lag independently of the selected Markdown."""
    scope = {"log_path": doc.path.relative_to(doc.root).as_posix()}
    common = {"scope": scope, "observed_at": None}
    sources = [dict(common, source="markdown", freshness="current", reason=None)]
    if doc.markdown_authority:
        sources.append(
            dict(
                common,
                source="projection",
                freshness={"synced": "current", "stale": "stale"}.get(
                    doc.sync_status, "unknown"
                ),
                reason=None if doc.sync_status == "synced" else doc.sync_status,
            )
        )
    return sources


def briefing_counts(doc: Document) -> tuple[dict, list[dict]]:
    """Use the delivery checklist denominator, with mutually exclusive states."""
    from collections import Counter

    def counts(tasks, incomplete):
        value = _checklist(tasks)
        if incomplete:
            value["completion_percent"] = None
        return {
            **value,
            "states": dict(Counter(t.effective_state for t in tasks)),
            "coverage": "partial" if incomplete else "complete",
        }

    stages = [s for s in doc.stages if s.is_delivery]
    totals = counts([t for s in stages for t in s.tasks], any(s.unknown_task_lines for s in stages))
    return totals, [
        {"stage": s.title, "line": s.line, "counts": counts(s.tasks, bool(s.unknown_task_lines))}
        for s in stages
    ]
