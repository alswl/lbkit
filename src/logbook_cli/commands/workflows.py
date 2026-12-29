"""Workflow template CLI."""

import click

from logbook_cli.commands import query_output
from logbook_cli.commands.common import (
    BASIS,
    DOCUMENT_TOKEN,
    DRY_RUN,
    JSON,
    LOG,
    ROOT,
    TOKEN,
    finish,
    options,
    resolve_root,
    route,
)
from logbook_cli.services import startup_prompt, workflow_pairs
from logbook_cli.services import workflows as service
from logbook_cli.services.common import Result


@click.group()
@ROOT
def workflow(root):
    """Inspect, check and fill approved workflow templates."""


@workflow.command("list")
@options(ROOT, JSON)
@click.option("--pair", is_flag=True)
def list_workflows(root, json, pair):
    finish(service.catalog(resolve_root(root), pair=pair), json)


@workflow.command("show")
@options(ROOT, click.argument("name"), JSON)
@click.option("--pair", is_flag=True)
def show(root, name, json, pair):
    reader = workflow_pairs if pair else service
    finish(Result(reader.inspect(resolve_root(root), name)), json)


@workflow.command("check")
@options(ROOT, click.argument("name"), JSON)
@click.option("--pair", is_flag=True)
def check(root, name, json, pair):
    reader = workflow_pairs if pair else service
    info = reader.inspect(resolve_root(root), name)
    finish(Result(info, 0 if info["contract_valid"] else 1), json)


@workflow.command("render")
@options(
    ROOT,
    click.argument("name"),
    click.option("--input-file", "inputs", required=True, metavar="FILE"),
    TOKEN,
    JSON,
)
@click.option("--pair", is_flag=True)
def render(root, name, inputs, token, json, pair):
    reader = workflow_pairs if pair else service
    finish(reader.render(resolve_root(root), name, inputs, token), json)


@workflow.command("diff")
@options(ROOT, LOG, JSON)
@click.option("--pair", is_flag=True)
def difference(root, log, json, pair):
    reader = workflow_pairs if pair else service
    finish(reader.difference(resolve_root(root), log), json)


@workflow.command("update")
@options(
    ROOT,
    click.argument("name"),
    click.option("--content-file", required=True),
    TOKEN,
    DRY_RUN,
    JSON,
)
@click.option("--pair", is_flag=True)
@click.option("--component", type=click.Choice(["docs", "prompt"]), default="docs")
@click.option("--expect-preview")
def replace(
    root, name, content_file, token, dry_run, json, pair, component, expect_preview
):
    """Replace one authorized template from a complete reviewed candidate."""
    if pair:
        return finish(
            workflow_pairs.update(
                resolve_root(root),
                name,
                component,
                content_file,
                token,
                dry_run,
                expect_preview,
            ),
            json,
        )
    if component != "docs" or expect_preview:
        raise click.UsageError("component and preview selection require --pair")
    finish(
        service.replace_template(
            resolve_root(root), name, content_file, token, dry_run
        ),
        json,
    )


@workflow.command("create")
@options(
    ROOT,
    click.argument("name"),
    click.option("--content-file", required=True),
    DRY_RUN,
    JSON,
)
def create(root, name, content_file, dry_run, json):
    """Create one template in an existing approved workflow docs directory."""
    finish(
        service.create_template(resolve_root(root), name, content_file, dry_run), json
    )


@workflow.command("init-prompt")
@options(
    ROOT,
    click.argument("name"),
    click.option("--log", required=True),
    click.option("--receipt-file", required=True),
    click.option("--project", required=True),
    click.option("--mind", required=True),
    click.option("--input-file", required=True),
    TOKEN,
    click.option("--expect-preview"),
    click.option("--docs-only-receipt", is_flag=True, help="Continue from an original docs-only create receipt."),
    DRY_RUN,
    JSON,
)
def init_prompt(
    root,
    name,
    log,
    receipt_file,
    project,
    mind,
    input_file,
    token,
    expect_preview,
    dry_run,
    json,
    docs_only_receipt,
):
    """Publish a complete absent Prompt or report the existing body diff."""
    finish(
        startup_prompt.initialize(
            resolve_root(root),
            name,
            input_file,
            token,
            log,
            receipt_file,
            project,
            mind,
            expect_preview,
            dry_run,
            docs_only=docs_only_receipt,
        ),
        json,
    )


@workflow.command("migrate")
@options(ROOT, click.argument("name"), DRY_RUN, JSON)
def migration(root, name, dry_run, json):
    """Inventory a legacy workflow and preview a parent declaration."""
    if not dry_run:
        raise click.UsageError("migration publication is deferred; use --dry-run")
    info = workflow_pairs.inspect(resolve_root(root), name)
    first = info["chain"][0] if info["chain"] else None
    parent = info["chain"][1]["name"] if len(info["chain"]) > 1 else None
    finish(
        Result(
            {
                "name": name,
                "action": "preserve",
                "source": first,
                "prompt_candidates": info["prompt_candidates"],
                "issues": info["issues"],
                "proposed_declaration": f"---\nparent: {parent}\n---\n"
                if parent
                else None,
            }
        ),
        json,
    )


@workflow.command("instance-status")
@options(ROOT, click.argument("name"), click.option("--log", required=True),
         click.option("--input-file", required=True), click.option("--receipt-file"), JSON)
def instance_status(root, name, log, input_file, receipt_file, json):
    """Report evidence and missing steps without creating an instance."""
    from logbook_cli.commands.common import run_query
    from logbook_cli.services.instance_status import instance_status as service

    run_query(
        service, query_output.instance_status, root, log, json,
        name=name, input_file=input_file, receipt_file=receipt_file,
    )


def register_status():
    route(
        workflow,
        "set-status",
        service.set_status,
        click.argument("name"),
        click.option(
            "--status",
            required=True,
            type=click.Choice(["draft", "available", "deprecated", "retired"]),
        ),
        BASIS,
        DOCUMENT_TOKEN,
        DRY_RUN,
    )
