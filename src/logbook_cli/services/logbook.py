"""Logbook discovery, inspection, and synchronization."""

import re

from logbook_cli.document import (
    EXIT_ISSUES,
    EXIT_USAGE,
    LbError,
    check_diagnostics,
    context,
    discover,
    parse,
    root_path,
    safe_path,
    stage_state,
    structure_summary,
    summary_lines,
)
from logbook_cli.format import MARKER_PATTERN
from logbook_cli.link_records import inspect_links, link_conclusions
from logbook_cli.services.common import Result, load, save
from logbook_cli.views import state_snapshot


def list_logs(root: str, projects_dir: str) -> Result:
    base = root_path(root)
    return Result(
        {"logbooks": [str(p.relative_to(base)) for p in discover(base, projects_dir)]}
    )


def run_diagnostics(doc) -> list[dict]:
    from logbook_cli.document import issue
    from logbook_cli.unified import misplaced_runs

    return [
        issue(doc, 1, "MISPLACED_RUN", message)
        for message in misplaced_runs(doc.root, doc.path)
    ]


def inspect(
    root: str, log: str, view: str = "context", *, no_link_content: bool = False
) -> Result:
    doc = load(root, log)
    from logbook_cli.execution import view as execution_view

    result = (
        state_snapshot(doc)
        if view == "state"
        else context(doc, no_link_content=no_link_content)
    )
    result["execution"] = execution_view(doc)
    if view == "context":
        result["run_coordinator"] = result["execution"]["run_coordinator"]
    if doc.markdown_authority:
        result["sync_status"] = doc.sync_status
    if view == "context" and (diagnostics := run_diagnostics(doc)):
        result["diagnostics"] = diagnostics
    return Result(result)


def validate(
    root: str,
    log: str | None,
    all: bool,
    projects_dir: str,
    *,
    no_link_content: bool = False,
    include_summary: bool = False,
) -> Result:
    if not all and not log:
        raise LbError("check requires LOG or --all", EXIT_USAGE)
    if all and log:
        raise LbError("check accepts either LOG or --all, not both", EXIT_USAGE)
    assert all or log is not None
    base = root_path(root)
    paths = discover(base, projects_dir) if all else [safe_path(base, log or "", field="LOG")]
    from logbook_cli.document import issue
    from logbook_cli.records import document_id

    docs = [parse(path, base) for path in paths]
    problems = []
    summaries = []
    identities: dict[str, str] = {}
    duplicate_ids = []
    for doc in docs:
        path = str(doc.path.relative_to(base))
        inspection = inspect_links(doc, no_link_content=no_link_content)
        diagnostics = check_diagnostics(doc, inspection) + run_diagnostics(doc)
        problems.extend(diagnostics)
        identity = document_id(doc)
        if identity and identity in identities:
            duplicate = issue(
                doc,
                1,
                "DUPLICATE_DOCUMENT_ID",
                "copied document identity also used by " + identities[identity],
            )
            duplicate_ids.append(duplicate)
            diagnostics.append(duplicate)
        if identity:
            identities[identity] = path
        if include_summary:
            summaries.append(
                {
                    "path": path,
                    "structure": structure_summary(diagnostics),
                    "link_conclusions": link_conclusions(inspection.links),
                }
            )
    problems.extend(duplicate_ids)
    return Result(
        {"diagnostics": problems, "logbooks": summaries} if include_summary else problems,
        EXIT_ISSUES if any(p["severity"] == "error" for p in problems) else 0,
    )


def sync(root: str, log: str, token: str, dry_run: bool) -> Result:
    doc = load(root, log)
    from logbook_cli.document import require_preflight_clear, require_token

    require_token(doc, token)
    require_preflight_clear(doc)
    changed = doc.text
    replacements = []
    changed_stages = 0
    for stage in doc.stages:
        expected = stage_state(stage)
        if stage.is_delivery and expected and stage.emoji != expected:
            old = doc.text[stage.heading_start : stage.heading_end]
            new = re.sub(
                r"^(##\s+)(?:" + MARKER_PATTERN + r"\s+)?", r"\1" + expected + " ", old
            )
            replacements.append((stage.heading_start, stage.heading_end, new))
            changed_stages += 1
    from logbook_cli.lifecycle import get

    managed = get(doc)["managed"]
    summaries = summary_lines(doc)
    for record in [] if managed else summaries:
        if not record["owned"] or record["target"] == record["raw"]:
            continue
        original = doc.text[record["start"] : record["end"]]
        newline = (
            "\r\n"
            if original.endswith("\r\n")
            else "\n"
            if original.endswith("\n")
            else ""
        )
        replacements.append(
            (record["start"], record["end"], record["target"] + newline)
        )
    for start, end, value in sorted(replacements, reverse=True):
        changed = changed[:start] + value + changed[end:]
    from logbook_cli.document import parse_text
    from logbook_cli.lifecycle import get, render

    if (
        get(doc)["managed"]
        or not doc.status_lines
        or any(
            r["raw"].startswith(("> 状态：❔ ", "> Status: ❔ "))
            for r in doc.status_lines
        )
    ):
        changed = render(parse_text(changed.encode(), doc.path, doc.root, source=doc))
    return save(
        doc,
        changed,
        dry_run,
        changed_stages=changed_stages,
        summary_updated=sum(
            1 for r in summaries if r["owned"] and r["target"] != r["raw"]
        ),
        summary_kept_human=sum(1 for r in summaries if not r["owned"]),
    )


def record_readiness(root, log, thinking, input_file, dry_run):
    import json

    from logbook_cli import state
    from logbook_cli.services.route_evidence import update_evidence

    doc = load(root, log)
    try:
        payload = json.loads(
            safe_path(doc.root, input_file, field="--input-file").read_bytes(),
            object_pairs_hook=state.unique_object,
        )
    except (OSError, ValueError) as exc:
        raise LbError("invalid route evidence input", EXIT_USAGE) from exc
    return Result(update_evidence(doc, thinking, payload, dry_run))
