"""Explicit Herdr pane entry points for protected macOS execution."""

import json
import sys

import click

from logbook_cli.commands.common import LOG, ROOT, resolve_root
from logbook_cli.services import managed_host


@click.group("host")
def host():
    """Launch a protected local macOS Agent or make a mediated request."""


@host.command("launch")
@ROOT
@LOG
@click.option("--cwd", required=True)
@click.option("--output", required=True)
@click.option("--write-dir")
@click.option("--task", "task_id")
@click.option("--term", type=click.IntRange(min=1))
@click.option("--binding", "binding_id")
@click.option("--assignment-revision", "revision", type=click.IntRange(min=1))
@click.option(
    "--codex-auth-file", help="Read existing Codex auth via private scratch state."
)
@click.option(
    "--trusted-loopback-proxy",
    help="Allow one operator-approved IPv4 loopback TCP endpoint.",
)
@click.option(
    "--codex-native-client",
    help="Absolute Codex TUI binary for the host-observed app-server lane.",
)
@click.argument("command", nargs=-1, type=click.UNPROCESSED, required=True)
def launch(
    root,
    log,
    cwd,
    output,
    write_dir,
    task_id,
    term,
    binding_id,
    revision,
    command,
    codex_auth_file,
    trusted_loopback_proxy,
    codex_native_client,
):
    code = managed_host.launch(
        resolve_root(root),
        log,
        cwd,
        output,
        write_dir,
        task_id,
        term,
        binding_id,
        revision,
        command,
        codex_auth_file=codex_auth_file,
        trusted_loopback_proxy=trusted_loopback_proxy,
        codex_native_client=codex_native_client,
    )
    if code:
        raise click.exceptions.Exit(code if code > 0 else 128 - code)


@host.command("request")
def request():
    """Send a JSON host request from standard input."""
    raw = sys.stdin.buffer.read(4 * managed_host.LIMIT + 1)
    if len(raw) > 4 * managed_host.LIMIT:
        raise click.UsageError("Managed request exceeds the size limit")
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise click.UsageError("Managed request requires valid JSON") from exc
    click.echo(json.dumps(managed_host.request_host(value)))
