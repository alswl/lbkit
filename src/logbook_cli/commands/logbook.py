"""Top-level logbook commands."""

from functools import partial

import click

from logbook_cli.commands import query_output
from logbook_cli.commands.common import (
    DOCUMENT_TOKEN as TOKEN,
)
from logbook_cli.commands.common import (
    DRY_RUN,
    JSON,
    LOG,
    PROJECTS,
    ROOT,
    finish,
    options,
    resolve_root,
    run_query,
)
from logbook_cli.services import logbook

NO_LINK_CONTENT = click.option(
    "--no-link-content",
    is_flag=True,
    help="Check link paths without reading local link targets for verification.",
)


@click.command("list", help="List project logbooks.")
@options(ROOT, PROJECTS, JSON)
def list_logs(root: str | None, projects_dir: str, json: bool) -> None:
    finish(logbook.list_logs(resolve_root(root), projects_dir), json, "list")


@click.command("context", help="Show context and the version token.")
@options(ROOT, LOG, NO_LINK_CONTENT, JSON)
def context(root: str | None, log: str, no_link_content: bool, json: bool) -> None:
    finish(
        logbook.inspect(resolve_root(root), log, no_link_content=no_link_content),
        json,
    )


@click.command("check", help="Check one logbook or all project logbooks.")
@options(
    ROOT,
    PROJECTS,
    click.argument("log", required=False),
    click.option("--all", is_flag=True),
    NO_LINK_CONTENT,
    JSON,
)
def check(
    root: str | None,
    projects_dir: str,
    log: str | None,
    all: bool,
    no_link_content: bool,
    json: bool,
) -> None:
    finish(
        logbook.validate(
            resolve_root(root),
            log,
            all,
            projects_dir,
            no_link_content=no_link_content,
            include_summary=not json,
        ),
        json,
        "check",
    )


@click.command("state", help="Show structured state and derived summary.")
@options(ROOT, LOG, JSON)
def state(root: str | None, log: str, json: bool) -> None:
    finish(logbook.inspect(resolve_root(root), log, "state"), json)


@click.command("sync", help="Synchronize stage markers and owned status summaries.")
@options(ROOT, LOG, TOKEN, DRY_RUN, JSON)
def sync(root: str | None, log: str, token: str, dry_run: bool, json: bool) -> None:
    finish(logbook.sync(resolve_root(root), log, token, dry_run), json)


@click.command(
    "state-set", help="Record lifecycle and generate its compact status line."
)
@options(
    ROOT,
    LOG,
    TOKEN,
    DRY_RUN,
    JSON,
    click.option(
        "--lifecycle",
        type=click.Choice(
            ["draft", "ready", "active", "paused", "completed", "terminated"]
        ),
        required=True,
    ),
    click.option("--basis", required=True),
)
def state_set(root, log, token, dry_run, json, lifecycle, basis):
    from logbook_cli.lifecycle import set_state

    finish(set_state(resolve_root(root), log, lifecycle, basis, token, dry_run), json)


@click.command(
    "recover", help="Preview or finish an interrupted document/state transaction."
)
@options(ROOT, LOG, DRY_RUN, JSON, click.option("--expect-version"))
def recover(root, log, dry_run, json, expect_version):
    from logbook_cli.services.common import recover as recover_document

    finish(recover_document(resolve_root(root), log, expect_version, dry_run), json)


def register(app: click.Group) -> None:
    for command in (
        list_logs,
        context,
        check,
        state,
        sync,
        state_set,
        recover,
        recovery,
        schedule,
        capabilities,
        briefing,
        overview,
        init_state,
        migrate_state,
        sync_state,
        route,
        record_readiness,
        preflight_diff,
        preflight_plan,
        preflight_observe,
        takeover_start,
        readiness,
    ):
        app.add_command(command)


@click.command("init-state", help="Initialize an explicitly associated new run.")
@options(
    ROOT,
    LOG,
    click.option("--name", required=True),
    click.option("--document", multiple=True),
    DRY_RUN,
    JSON,
)
def init_state(root, log, name, document, dry_run, json):
    from logbook_cli import unified
    from logbook_cli.document import root_path, safe_path
    from logbook_cli.services.common import Result

    base = root_path(resolve_root(root))
    finish(
        Result(unified.initialize(base, safe_path(base, log, field="LOG"), name, document, dry_run)),
        json,
    )


@click.command("migrate-state", help="Preview, apply or roll back a legacy run conversion.")
@options(
    ROOT,
    LOG,
    click.option("--name", required=True),
    click.option("--document", multiple=True),
    click.option("--apply", "apply", is_flag=True, help="Execute the reviewed plan."),
    click.option("--rollback", is_flag=True, help="Select rollback of an applied plan."),
    click.option("--expect-plan", help="Token from the corresponding dry-run."),
    DRY_RUN,
    JSON,
)
def migrate_state(root, log, name, document, apply, rollback, expect_plan, dry_run, json):
    from logbook_cli import legacy_migration
    from logbook_cli.document import EXIT_USAGE, LbError

    if apply == dry_run or bool(expect_plan) != apply:
        raise LbError("Choose --dry-run or --apply --expect-plan TOKEN.", EXIT_USAGE)
    finish(
        legacy_migration.run(
            resolve_root(root), log, name, document,
            dry_run=dry_run, is_rollback=rollback, token=expect_plan,
        ),
        json,
    )


@click.command("sync-state", help="Explicitly project Markdown into unified run state.")
@options(ROOT, LOG, DRY_RUN, JSON)
def sync_state(root, log, dry_run, json):
    from logbook_cli.repository import sync_document
    from logbook_cli.services.common import Result

    finish(Result(sync_document(resolve_root(root), log, dry_run)), json)


@click.command("route", help="Show the reviewable route and its fingerprint.")
@options(ROOT, LOG, JSON)
def route(root, log, json):
    from logbook_cli.services.common import Result, load
    from logbook_cli.services.route_scope import route_scope

    finish(Result(route_scope(load(resolve_root(root), log))), json)


@click.command("record-readiness", help="Save an append-only update to bound Thinking.")
@options(
    ROOT,
    LOG,
    click.option("--thinking", required=True),
    click.option("--input-file", required=True),
    DRY_RUN,
    JSON,
)
def record_readiness(root, log, thinking, input_file, dry_run, json):
    finish(
        logbook.record_readiness(
            resolve_root(root), log, thinking, input_file, dry_run
        ),
        json,
    )


@click.command(
    "preflight-plan", help="Save the approved self-check declaration for a Task."
)
@options(
    ROOT,
    LOG,
    click.option("--task-id", required=True),
    click.option("--input-file", required=True),
    click.option("--expect-execution-version", required=True),
    DRY_RUN,
    JSON,
)
def preflight_plan(
    root, log, task_id, input_file, expect_execution_version, dry_run, json
):
    from logbook_cli.services.preflight_plan import save

    finish(
        save(
            resolve_root(root),
            log,
            task_id,
            input_file,
            expect_execution_version,
            dry_run,
        ),
        json,
    )


@click.command("preflight-observe", help="Read and cache the reply to a preparation operation.")
@options(ROOT, LOG, click.option("--input-file", required=True), DRY_RUN, JSON)
def preflight_observe(root, log, input_file, dry_run, json):
    from logbook_cli.services.self_check import collect

    finish(collect(resolve_root(root), log, input_file, dry_run), json)


@click.command("readiness", help="Inspect recorded evidence for a task start.")
@options(
    ROOT,
    LOG,
    click.option("--task-id", required=True),
    click.option("--actor", required=True),
    click.option(
        "--action", type=click.Choice(["dispatch", "takeover"]), default="dispatch"
    ),
    JSON,
)
def readiness(root, log, task_id, actor, action, json):
    from logbook_cli import task_identity, unified
    from logbook_cli.services.common import Result, load
    from logbook_cli.services.readiness import evaluate

    doc = load(resolve_root(root), log)
    task_identity.lookup(doc, task_id)
    _, run = unified.locate(doc.root, doc.path, required=True)
    finish(Result(evaluate(doc, run, task_id, actor, action)), json)


@click.command(
    "takeover-start", help="Reserve or resolve a Captain first-start intent."
)
@options(
    ROOT,
    LOG,
    click.option("--task-id", required=True),
    click.option("--actor", required=True),
    click.option("--operation-id", required=True),
    click.option("--expect-execution-version", required=True),
    click.option(
        "--transition",
        type=click.Choice(["reserve", "started", "not_started"]),
        required=True,
    ),
    click.option("--evidence"),
    JSON,
)
def takeover_start(
    root,
    log,
    task_id,
    actor,
    operation_id,
    expect_execution_version,
    transition,
    evidence,
    json,
):
    from logbook_cli.services.readiness import record_takeover

    finish(
        record_takeover(
            resolve_root(root),
            log,
            task_id,
            actor,
            operation_id,
            expect_execution_version,
            transition,
            evidence,
        ),
        json,
    )


@click.command("recovery", help="Review interrupted work without consuming messages.")
@options(ROOT, LOG, JSON, click.option("--live", is_flag=True, help="Check configured current sessions and the listener lock."))
def recovery(root, log, json, live):
    from logbook_cli.services.recovery import recover_view

    run_query(recover_view, query_output.recovery, root, log, json, live=live)


@click.command("schedule", help="Preview a route-ordered batch without reserving seats.")
@options(ROOT, LOG, JSON, click.option("--resources", metavar="FILE"),
         click.option("--live", is_flag=True, help="Check authorized targets and capacity."))
def schedule(root, log, json, resources, live):
    from logbook_cli.services.schedule import schedule_view

    run_query(schedule_view, query_output.schedule, root, log, json, resources=resources, live=live)


@click.command("capabilities", help="Describe layout support and version requirements.")
@options(ROOT, LOG, JSON, click.option("--task-id"))
def capabilities(root, log, json, task_id):
    from logbook_cli.services.capabilities import capabilities as inspect_layout

    run_query(inspect_layout, query_output.capabilities, root, log, json, task_id=task_id)


@click.command("briefing", help="Summarize current delivery and recorded blockers offline.")
@options(ROOT, LOG, JSON)
def briefing(root, log, json):
    from logbook_cli.services.briefing import briefing as summarize

    run_query(summarize, query_output.briefing, root, log, json)


@click.command("preflight-diff", help="Compare scoped preparation evidence offline.")
@options(ROOT, LOG, click.option("--task-id", required=True), click.option("--actor",required=True),
         click.option("--action",type=click.Choice(["dispatch","takeover"]),required=True),JSON)
def preflight_diff(root,log,task_id,actor,action,json):
    from logbook_cli.services.preflight_diff import preflight_diff as compare

    run_query(
        compare, query_output.preflight_diff, root, log, json,
        task_id=task_id, actor=actor, action=action,
    )


@click.command("overview", help="Present a reviewed Activity mapping by Stage.")
@options(ROOT, LOG, click.option("--input-file", required=True),
         click.option("--format", "fmt", type=click.Choice(["json","mermaid","html","text"]), default="text"),
         click.option("--activity"), click.option("--width", type=click.IntRange(min=24), default=100))
def overview(root, log, input_file, fmt, activity, width):
    from logbook_cli.commands.overview import present
    from logbook_cli.services.overview import overview as inspect

    run_query(
        inspect, partial(present, fmt=fmt, width=width), root, log, fmt == "json",
        input_file=input_file, activity=activity,
    )
