"""Guidance handoff entry points and cross-command admission."""

import json
from functools import wraps
from pathlib import Path

import click

from logbook_cli.commands.common import (
    JSON,
    LOG,
    ROOT,
    TOKEN,
    finish,
    options,
    resolve_root,
)
from logbook_cli.document import safe_path
from logbook_cli.services import captain_handoff as handoff
from logbook_cli.services.common import Result


@click.group("guidance-handoff")
@ROOT
def guidance(root):
    """Transfer operator focus and recover guidance before Captain advancement."""


def read_input(root, input_file):
    try:
        return json.loads(
            safe_path(
                Path(root).resolve(), input_file, field="--input-file"
            ).read_text()
        )
    except ValueError as exc:
        raise click.BadParameter(
            "expected a JSON evidence object", param_hint="--input-file"
        ) from exc


@guidance.command("start")
@options(ROOT, LOG, TOKEN, JSON)
@click.option("--task-id", required=True)
@click.option("--binding-id", required=True)
@click.option("--input-file", required=True)
def start(root, log, token, json, task_id, binding_id, input_file):
    root = resolve_root(root)
    with handoff.starting() as (base, captain):
        result = handoff.start(
            root,
            base,
            captain,
            log,
            task_id,
            binding_id,
            token,
            read_input(root, input_file),
        )
    finish(Result(result), json)


@guidance.command("inspect")
@options(ROOT, JSON)
@click.option("--log", help="Limit the result to the exact Run Logbook.")
def inspect(root, json, log):
    base = handoff.authority()
    scope = Path(resolve_root(root)).resolve()
    target = safe_path(scope, log, field="--log") if log else None
    finish(
        Result(
            {
                "handoffs": [
                    handoff.public(item)
                    for item in handoff.durable_state(base).values()
                    if target is None
                    or (item["root"] == str(scope) and item["log"] == str(target))
                ]
            }
        ),
        json,
    )


@guidance.command("challenge")
@ROOT
@click.argument("handoff_id")
@click.option("--focus-loss-basis")
@click.option("--recovery-basis")
def challenge(root, handoff_id, focus_loss_basis, recovery_basis):
    base = handoff.authority()
    _, entry = handoff.current(base, handoff_id)
    click.echo(handoff.challenge(entry, focus_loss_basis, recovery_basis), nl=False)


@guidance.command("return")
@options(ROOT, JSON)
@click.argument("handoff_id")
@click.option("--signature-file", required=True)
@click.option("--focus-loss-basis")
@click.option("--recovery-basis")
def admit_return(
    root, json, handoff_id, signature_file, focus_loss_basis, recovery_basis
):
    root = resolve_root(root)
    with handoff.serialized() as base:
        result = handoff.admit_return(
            root, base, handoff_id, signature_file, focus_loss_basis, recovery_basis
        )
    finish(Result(result), json)


@guidance.command("finish-recovery")
@options(ROOT, JSON)
@click.argument("handoff_id")
@click.option("--input-file", required=True)
@click.option("--recovery-generation", type=click.IntRange(min=1), default=1)
def finish_recovery(root, json, handoff_id, input_file, recovery_generation):
    root = resolve_root(root)
    with handoff.serialized() as base:
        result = handoff.finish_recovery(
            base, handoff_id, read_input(root, input_file), recovery_generation
        )
    finish(Result(result), json)


# These callbacks observe state without advancing work. Other leaf commands share the gate,
# including legacy routes and native passthrough commands with write effects.
READ_ONLY = frozenset(
    {
        "agent wait",
        "agent inspect",
        "agent herdr capacity",
        "agent monitoring context",
        "agent observation context",
        "dispatch list",
        "dispatch show",
        "log check",
        "log context",
        "log execution context",
        "log list",
        "log report",
        "log capabilities",
        "log briefing",
        "log overview",
        "log preflight-diff",
        "log route",
        "log state",
        "task list",
        "task show",
        "task result-status",
        "task ownership",
        "task dispatch-check",
        "task executor",
        "task execution-check",
        "task authority-challenge",
        "task agent inspect",
        "agent orca claim-context",
        "task next",
        "skill list",
        "skill show",
        "skill history",
        "skill usage",
        "skill verify-execution",
    }
)
HOST_MEDIATED = frozenset(
    {
        "host launch",
        "host request",
        "agent herdr bridge-serve",
        "agent orca herdr-bridge",
    }
)


def protect(callback, *, track_delivery=False, local_edit=False):
    @wraps(callback)
    def run(*args, **kwargs):
        with handoff.admission(
            local_edit=local_edit,
            track_delivery=track_delivery and not kwargs.get("dry_run", False),
        ):
            return callback(*args, **kwargs)

    return run


def register_admission(group, prefix=""):
    for name, command in group.commands.items():
        path = f"{prefix} {name}".strip()
        if command is guidance:
            continue
        if isinstance(command, click.Group):
            register_admission(command, path)
        elif (
            command.callback is not None
            and path not in READ_ONLY
            and path not in HOST_MEDIATED
        ):
            command.callback = protect(
                command.callback,
                local_edit=path == "task local-edit",
                track_delivery=path in {"agent send", "task agent send"},
            )
