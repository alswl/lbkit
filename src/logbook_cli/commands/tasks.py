"""Task command group; business rules live in services.tasks."""

import click

from logbook_cli.commands import query_output
from logbook_cli.commands.common import (
    CONFIRMED,
    DECISION,
    DRY_RUN,
    JSON,
    LOG,
    PROJECTS,
    ROOT,
    STAGE,
    TASK,
    TEXT,
    finish,
    options,
    resolve_root,
    run_query,
)
from logbook_cli.commands.common import (
    DOCUMENT_TOKEN as TOKEN,
)
from logbook_cli.format import NOTE_KINDS
from logbook_cli.services import tasks


@click.group(help="Query or safely edit logbook tasks.")
@ROOT
def task(root: str | None) -> None:
    pass


@task.command("list")
@options(
    ROOT,
    PROJECTS,
    click.argument("log", required=False),
    click.option("--stage"),
    click.option(
        "--status", type=click.Choice(["todo", "in-progress", "done", "skipped"])
    ),
    click.option("--human", is_flag=True),
    click.option("--with-execution", is_flag=True, help="Include recorded execution in JSON."),
    click.option("--group-execution", is_flag=True, help="Group execution rows for Overview."),
    JSON,
)
def list_tasks(
    root: str | None,
    projects_dir: str,
    log: str | None,
    stage: str | None,
    status: str | None,
    human: bool,
    json: bool,
    with_execution: bool,
    group_execution: bool,
) -> None:
    if with_execution and not json:
        raise click.UsageError("--with-execution requires --json")
    if group_execution and not with_execution:
        raise click.UsageError("--group-execution requires --with-execution --json")
    finish(
        tasks.list_tasks(
            resolve_root(root), log, projects_dir, stage, status, human,
            with_execution, group_execution,
        ),
        json,
        "tasks",
    )


@task.command("next")
@options(ROOT, LOG, JSON)
def next_task(root: str | None, log: str, json: bool) -> None:
    finish(tasks.next_task(resolve_root(root), log), json, "next")


@task.command("add")
@options(
    ROOT,
    LOG,
    STAGE,
    TEXT,
    TOKEN,
    DRY_RUN,
    JSON,
    click.option("--before-line", type=int),
    click.option("--before-task"),
)
def add(
    root: str | None,
    log: str,
    stage: str,
    text: str,
    token: str,
    dry_run: bool,
    json: bool,
    before_line: int | None,
    before_task: str | None,
) -> None:
    finish(
        tasks.add(
            resolve_root(root),
            log,
            stage,
            text,
            token,
            dry_run,
            before_line,
            before_task,
        ),
        json,
    )


@task.command("update")
@options(
    ROOT,
    LOG,
    STAGE,
    TASK,
    TOKEN,
    DRY_RUN,
    JSON,
    click.option("--status", required=True),
    CONFIRMED,
)
def update(
    root: str | None,
    log: str,
    stage: str,
    task: str,
    token: str,
    dry_run: bool,
    json: bool,
    status: str,
    confirmed: bool,
) -> None:
    finish(
        tasks.update(
            resolve_root(root),
            log,
            stage,
            task,
            status,
            token,
            dry_run,
            confirmed=confirmed,
        ),
        json,
    )


@task.command("artifact")
@options(
    ROOT,
    LOG,
    STAGE,
    TASK,
    TOKEN,
    DRY_RUN,
    CONFIRMED,
    JSON,
    click.option("--artifact", required=True),
)
def artifact(
    root: str | None,
    log: str,
    stage: str,
    task: str,
    token: str,
    dry_run: bool,
    json: bool,
    confirmed: bool,
    artifact: str,
) -> None:
    finish(
        tasks.note(
            resolve_root(root),
            log,
            stage,
            task,
            artifact,
            "产物",
            token,
            dry_run,
            confirmed=confirmed,
        ),
        json,
    )


@task.command("note")
@options(
    ROOT,
    LOG,
    STAGE,
    TASK,
    TOKEN,
    DRY_RUN,
    CONFIRMED,
    JSON,
    TEXT,
    click.option("--kind", type=click.Choice(NOTE_KINDS)),
    click.option("--replace-line", type=click.IntRange(min=1)),
)
def note(
    root: str | None,
    log: str,
    stage: str,
    task: str,
    token: str,
    dry_run: bool,
    json: bool,
    confirmed: bool,
    text: str,
    kind: str | None,
    replace_line: int | None,
) -> None:
    finish(
        tasks.note(
            resolve_root(root),
            log,
            stage,
            task,
            text,
            kind,
            token,
            dry_run,
            replace_line,
            confirmed=confirmed,
        ),
        json,
    )


@task.command("rewrite")
@options(ROOT, LOG, STAGE, TASK, TOKEN, DRY_RUN, CONFIRMED, JSON, TEXT, DECISION)
@click.option(
    "--assign-repo",
    help="Explicitly assign an unassigned task; repository name without @.",
)
def rewrite(
    root: str | None,
    log: str,
    stage: str,
    task: str,
    token: str,
    dry_run: bool,
    json: bool,
    confirmed: bool,
    text: str,
    decision: str,
    assign_repo: str | None,
) -> None:
    finish(
        tasks.rewrite(
            resolve_root(root),
            log,
            stage,
            task,
            text,
            decision,
            token,
            dry_run,
            assign_repo,
            confirmed=confirmed,
        ),
        json,
    )


@task.command("split")
@options(
    ROOT,
    LOG,
    click.option("--stage"),
    click.option("--task"),
    TOKEN,
    DRY_RUN,
    JSON,
    DECISION,
)
@click.option("--input-file")
@click.option(
    "--into",
    "texts",
    multiple=True,
    required=False,
    help="Replacement task text, in approved order; repeat at least twice.",
)
def split(
    root: str | None,
    log: str,
    stage: str,
    task: str,
    token: str,
    dry_run: bool,
    json: bool,
    decision: str,
    texts: tuple[str, ...],
    input_file: str | None,
) -> None:
    if input_file:
        if stage or task or texts:
            raise click.UsageError(
                "--input-file cannot be combined with --stage/--task/--into"
            )
        finish(
            tasks.replace_bound(
                resolve_root(root), log, input_file, decision, token, dry_run
            ),
            json,
        )
        return
    if not stage or not task or not texts:
        raise click.UsageError("provide --input-file or --stage/--task/--into")
    finish(
        tasks.split(
            resolve_root(root), log, stage, task, texts, decision, token, dry_run
        ),
        json,
    )


@task.command("resolve")
@options(
    ROOT,
    LOG,
    STAGE,
    TASK,
    TOKEN,
    DRY_RUN,
    JSON,
    DECISION,
    click.option(
        "--as",
        "disposition",
        required=True,
        type=click.Choice(["human-cancelled", "not-applicable"]),
    ),
    click.option("--note", required=True),
)
def resolve(
    root: str | None,
    log: str,
    stage: str,
    task: str,
    token: str,
    dry_run: bool,
    json: bool,
    decision: str,
    disposition: str,
    note: str,
) -> None:
    finish(
        tasks.resolve(
            resolve_root(root),
            log,
            stage,
            task,
            disposition,
            decision,
            note,
            token,
            dry_run,
        ),
        json,
    )


def selected_id(params):
    """Capture the stable identity before a rewrite changes the task text."""
    from logbook_cli.document import LbError, find_task
    from logbook_cli.services.common import load
    from logbook_cli.task_identity import bindings

    try:
        doc = load(resolve_root(params.get("root")), params["log"], load_dependencies=False)
        item = find_task(doc, params["stage"], params["task"])
        return next((k for k,(t,_,_) in bindings(doc).items() if t.line==item.line),None)
    except (LbError,OSError,ValueError):
        return None


@task.command("result-status", help="Inspect remaining result registration steps.")
@options(ROOT, LOG, click.argument("task_id"), click.option("--ref", required=True),
         click.option("--receipt-file", metavar="FILE"), JSON)
def result_status(root, log, task_id, ref, receipt_file, json):
    from logbook_cli.services.result_status import result_status as inspect_result

    run_query(
        inspect_result, query_output.result_status, root, log, json,
        task_id=task_id, ref=ref, receipt_file=receipt_file,
    )


@task.command("ownership", help="Explain execution responsibility and handoff evidence.")
@options(ROOT, LOG, click.argument("task_id"), JSON)
def ownership(root, log, task_id, json):
    from logbook_cli.services.ownership import ownership as inspect_ownership

    run_query(
        inspect_ownership, query_output.ownership, root, log, json, task_id=task_id
    )


@task.command("dispatch-check")
@options(ROOT, LOG, click.argument("task_id"), click.option("--live", is_flag=True), JSON)
def dispatch_check(root, log, task_id, live, json):
    """Explain the next preparation step without allocating or sending."""
    from logbook_cli.services.dispatch_check import dispatch_check as service

    run_query(
        service, query_output.dispatch_check, root, log, json, task_id=task_id, live=live
    )
