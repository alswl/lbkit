"""Installed command group for local Stacks metadata."""

from __future__ import annotations

import errno
import json
import os
from dataclasses import asdict, dataclass, field
from typing import Any

import click

from logbook_cli.commands.common import JSON, resolve_root
from logbook_cli.document import LbError, root_path
from logbook_cli.services import stack_build, stacks

EXITS = {"ok": 0, "empty": 0, "no_match": 0, "invalid": 1, "stale": 1,
         "missing": 3, "io_error": 3, "conflict": 4}


@dataclass
class StackResult:
    command: str
    status: str = "ok"
    results: list[dict[str, Any]] = field(default_factory=list)
    diagnostics: list[stacks.Diagnostic] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    schema_version: int = 1


def emit(result: StackResult, as_json: bool) -> None:
    result.diagnostics.sort(key=lambda item: (item.path or "", item.line or 0,
                                              item.code, item.message))
    if as_json:
        click.echo(json.dumps(asdict(result), ensure_ascii=False))
    elif result.diagnostics:
        for diagnostic in result.diagnostics:
            location = diagnostic.path or "-"
            if diagnostic.line is not None:
                location += f":{diagnostic.line}"
            click.echo(f"{diagnostic.code} {location} {diagnostic.message}", err=True)
        for path in result.updated:
            click.echo(f"Updated {path}", err=True)
    else:
        if result.status == "empty":
            click.echo("Stacks catalog is empty.")
        elif result.status == "no_match":
            click.echo("No matches.")
        if result.command == "build":
            click.echo(f"Stacks build updated {len(result.updated)} file(s).")
        elif result.command == "check" and result.status == "ok":
            click.echo("Stacks check passed.")
        for hit in result.results:
            if result.command == "find":
                ready = "yes" if hit["ready"] else "no"
                values = (hit["id"], hit["title"], hit["path"], f"score={hit['score']}",
                          f"ready={ready}")
            else:
                values = tuple(hit[key] for key in
                               ("card_id", "kind", "label", "target", "card_path"))
            click.echo("\t".join(values))
    if EXITS[result.status]:
        raise click.exceptions.Exit(EXITS[result.status])


def execute(result: StackResult, snapshot: stacks.Snapshot, **options: Any) -> None:
    directory = snapshot.info("stacks")
    if directory is None:
        raise stacks.StackError("missing", "STACKS_MISSING",
                                "Create stacks/catalog.yaml to enable Stacks.", "stacks")
    if result.command == "build":
        with stack_build.writer(snapshot) as fd:
            sources = stacks.load(snapshot)
            outputs = stack_build.render(sources)
            stale = stack_build.stale_outputs(snapshot, outputs)
            stack_build.publish(snapshot, fd, outputs, stale, result.updated)
    else:
        sources = stacks.load(snapshot)
        if result.command == "find":
            result.results = stacks.find(sources.cards, **options)
        elif result.command == "resources":
            result.results = stacks.resources(sources.cards, **options)
        else:
            outputs = stack_build.render(sources)
            stale = stack_build.stale_outputs(snapshot, outputs)
            if stale:
                result.status = "stale"
                result.diagnostics = stack_build.stale_diagnostics(stale)
        snapshot.recheck()
    if result.status == "ok":
        if not sources.cards:
            result.status = "empty"
        elif result.command in ("find", "resources") and not result.results:
            result.status = "no_match"


def run(command: str, as_json: bool, **options: Any) -> None:
    result = StackResult(command)
    try:
        root = root_path(resolve_root(None))
        fd = os.open(root, stacks.DIR_FLAGS)
    except (LbError, OSError):
        result.status = "io_error"
        result.diagnostics = [stacks.Diagnostic("ROOT_ERROR", "Cannot open the repository root.")]
    else:
        try:
            execute(result, stacks.Snapshot(fd, root), **options)
        except stacks.StackError as exc:
            result.status = exc.status
            result.results = []
            result.diagnostics = list(exc.diagnostics)
        except OSError as exc:
            result.status = "io_error"
            result.results = []
            message = os.strerror(exc.errno or errno.EIO)
            result.diagnostics = [stacks.Diagnostic("IO_ERROR", message)]
        finally:
            os.close(fd)
    emit(result, as_json)


def slug_option(ctx: click.Context, param: click.Parameter, value: Any) -> Any:
    values = value if isinstance(value, tuple) else (value,)
    if any(item is not None and not stacks.SLUG.fullmatch(item) for item in values):
        raise click.BadParameter("expected a lowercase ASCII slug")
    return value


@click.group()
def stack() -> None:
    """Query and refresh the repository's Stacks catalog."""


@stack.command()
@click.argument("query", required=False, default="")
@click.option("--ready", is_flag=True, help="Select ready cards.")
@click.option("--tag", "tags", multiple=True, callback=slug_option)
@click.option("--provider", callback=slug_option)
@click.option("--resource-kind", "kind", type=click.Choice(stacks.KINDS))
@JSON
def find(query: str, ready: bool, tags: tuple[str, ...], provider: str | None,
         kind: str | None, json: bool) -> None:
    """Find cards by keywords and structured filters."""
    run("find", json, query=query, ready=ready, tags=tags, provider=provider, kind=kind)


@stack.command()
@click.argument("id", required=False, callback=slug_option)
@click.option("--kind", type=click.Choice(stacks.KINDS))
@JSON
def resources(id: str | None, kind: str | None, json: bool) -> None:
    """List resources for one card or the full catalog."""
    run("resources", json, identity=id, kind=kind)


@stack.command()
@JSON
def check(json: bool) -> None:
    """Validate source and compare generated bytes without writing."""
    run("check", json)


@stack.command()
@JSON
def build(json: bool) -> None:
    """Refresh the generated index and README region."""
    run("build", json)


@stack.command()
@click.argument("card", callback=slug_option)
@click.option("--log-id", required=True, callback=slug_option)
@click.option("--status", type=click.Choice(["trial", "verified"]), required=True)
@click.option("--evidence", required=True)
@click.option("--dry-run", is_flag=True)
@click.option("--expect-preview")
@JSON
def use(card, log_id, status, evidence, dry_run, expect_preview, json):
    """Preview or confirm one registered card use."""
    from logbook_cli.commands.common import finish
    from logbook_cli.commands.query_output import query_error
    from logbook_cli.commands.query_output import stack_use as present
    from logbook_cli.query_contract import QueryFailure
    from logbook_cli.services import stack_use

    if dry_run == bool(expect_preview):
        raise click.UsageError("Choose --dry-run or --expect-preview TOKEN.")
    try:
        data = stack_use.use(
            resolve_root(None), card, log_id, status, evidence, dry_run, expect_preview
        )
    except QueryFailure as exc:
        result = query_error(exc)
    else:
        result = present(data)
    finish(result, json)
