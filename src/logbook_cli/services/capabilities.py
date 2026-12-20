"""Layout support and provenance for one request, never a write authorization."""

from logbook_cli import views
from logbook_cli.commands.common import query_gap, query_scope, write_requirements
from logbook_cli.document import EXIT_PATH, LbError
from logbook_cli.services.common import query_snapshot


def locate(doc, task_id, *, preview=False):
    rows = views.query_tasks(doc, preview=preview)
    for row in rows:
        if task_id and row["id"] == task_id:
            return {"task_id": task_id, **row["locator"]}, None
    reason = next(
        (r["identity_gap"] for r in rows if r["identity_gap"]), "missing_identity"
    )
    return None, reason


def operations(doc):
    unified = doc.markdown_authority
    rules = write_requirements(doc)
    if unified:
        rules["monitoring"]["context"] = "agent monitoring context"
    rules["template"] = {
        "expect_version": True,
        "source": "version_token",
        "context": "workflow show",
    }
    rules["sync"] = {"expect_version": False, "source": None, "context": None}
    result = {}
    for domain, layout, names in (
        (
            "document",
            None,
            ("task artifact", "task complete", "task identify", "task update"),
        ),
        ("document", False, ("task record-result", "task accept", "log sync")),
        ("sync", True, ("log sync-state",)),
        (
            "execution",
            True,
            (
                "task assign",
                "task bind-execution",
                "task result-source",
                "task agent send",
            ),
        ),
        ("execution", None, ("log execution record",)),
        ("monitoring", True, ("agent monitoring configure",)),
        ("monitoring", False, ("agent observation configure",)),
        ("monitoring", None, ("agent answer submit",)),
        ("template", None, ("workflow render",)),
    ):
        supported = layout is None or layout == unified
        requires_sync = layout is True and domain == "execution"
        reason = None
        if not supported:
            reason = "unsupported_layout"
        elif requires_sync and doc.sync_status != "synced":
            reason = "sync_required"
        for name in names:
            result[name] = {
                **rules[domain],
                "domain": domain,
                "available": reason is None,
                "reason": reason,
                "requires_synced_projection": requires_sync,
            }
    return result


def capabilities(root, log, *, task_id=None):
    doc = query_snapshot(root, log).doc
    layout = "unified" if doc.markdown_authority else "legacy"
    locator, gaps = None, []
    if task_id is not None:
        locator, reason = locate(doc, task_id)
        if not locator:
            raise LbError(reason, EXIT_PATH)
    ops = operations(doc)
    if doc.markdown_authority and doc.sync_status != "synced":
        gaps.append(
            query_gap("sync_required", "projection", next_action="log sync-state")
        )
    lines = [f"{layout} / {doc.sync_status}"]
    if locator:
        lines.append(f"{task_id} {locator['path']}:{locator['line']}")
    lines.extend(
        f"{name}: {op['reason'] or op['context'] or 'no token'}"
        for name, op in ops.items()
    )
    return dict(
        scope=query_scope(doc, task_id=task_id),
        decision="inspect",
        sources=views.query_sources(doc),
        gaps=gaps,
        layout=layout,
        projection=doc.sync_status,
        operations=ops,
        locator=locator,
        text="\n".join(lines),
    )
