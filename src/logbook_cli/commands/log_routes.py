"""Register Logbook aliases, reports and execution facts."""

import click

from logbook_cli.commands import links, logbook, run
from logbook_cli.commands.common import (
    DRY_RUN,
    INPUT,
    JSON,
    LOG,
    ROOT,
    TOKEN,
    finish,
    options,
    resolve_root,
    route,
)
from logbook_cli.services import execution
from logbook_cli.services import workflows as workflow_service
from logbook_cli.services.common import Result


@click.group("log")
@ROOT
def log(root):
    """Inspect and maintain a logbook and its derived reports."""


logbook.register(log)
log.add_command(links.link, "links")
log.add_command(run.run, "events")


@log.command("create")
@options(
    ROOT,
    click.argument("output"),
    click.option("--from-workflow", "name", required=True),
    INPUT,
    TOKEN,
    DRY_RUN,
    JSON,
)
@click.option("--pair", is_flag=True)
@click.option("--expect-preview")
@click.option("--recovery-dir")
def create_log(
    root,
    output,
    name,
    input_file,
    token,
    dry_run,
    json,
    pair,
    expect_preview,
    recovery_dir,
):
    if not pair and (expect_preview or recovery_dir):
        raise click.UsageError("preview and recovery options require --pair")
    finish(
        workflow_service.instantiate(
            resolve_root(root),
            name,
            input_file,
            token,
            output,
            dry_run,
            pair=pair,
            preview=expect_preview,
            recovery_dir=recovery_dir,
        ),
        json,
    )


@log.command("report")
@options(
    ROOT,
    LOG,
    run.THINKING,
    run.RUN_ID,
    run.SCOPE,
    click.option(
        "--view", type=click.Choice(["closeout", "metrics"]), default="closeout"
    ),
    JSON,
)
def report(root, log, thinking, run_id, scope, view, json):
    from logbook_cli.services import closeout

    result = getattr(closeout, view)(resolve_root(root), log, thinking, run_id, scope)
    finish(result if isinstance(result, Result) else Result(result), json, view)


@click.group("execution")
def execution_commands():
    """Record attributed execution facts and inspect delegation constraints."""


log.add_command(execution_commands)
route(execution_commands, "context", execution.context, LOG)
route(execution_commands, "record", execution.record, LOG, INPUT, TOKEN, DRY_RUN)
