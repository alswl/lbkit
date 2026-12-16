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
def guidance():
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
    with handoff.serialized(root) as base:
        result = handoff.start(
            root, base, log, task_id, binding_id, token, read_input(root, input_file)
        )
    finish(Result(result), json)


@guidance.command("inspect")
@options(ROOT, JSON)
def inspect(root, json):
    base = handoff.authority(resolve_root(root))
    finish(
        Result(
            {"handoffs": [handoff.public(item) for item in handoff.load(base).values()]}
        ),
        json,
    )


@guidance.command("challenge")
@ROOT
@click.argument("handoff_id")
def challenge(root, handoff_id):
    base = handoff.authority(resolve_root(root))
    _, entry = handoff.current(base, handoff_id)
    click.echo(handoff.challenge(entry), nl=False)


@guidance.command("return")
@options(ROOT, JSON)
@click.argument("handoff_id")
@click.option("--signature-file", required=True)
def admit_return(root, json, handoff_id, signature_file):
    root = resolve_root(root)
    with handoff.serialized(root) as base:
        result = handoff.admit_return(root, base, handoff_id, signature_file)
    finish(Result(result), json)


@guidance.command("finish-recovery")
@options(ROOT, JSON)
@click.argument("handoff_id")
@click.option("--input-file", required=True)
def finish_recovery(root, json, handoff_id, input_file):
    root = resolve_root(root)
    with handoff.serialized(root) as base:
        result = handoff.finish_recovery(
            root, base, handoff_id, read_input(root, input_file)
        )
    finish(Result(result), json)


# These callbacks only inspect data. All other leaf commands share the gate,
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
        "log route",
        "log state",
        "log status",
        "log tasks",
        "task list",
        "task show",
        "task agent inspect",
        "task next",
        "skill list",
        "skill show",
        "skill history",
        "skill usage",
    }
)


def protect(callback):
    @wraps(callback)
    def run(*args, **kwargs):
        root = resolve_root(kwargs.get("root"))
        with handoff.serialized(root) as base:
            handoff.guard(base)
            return callback(*args, **kwargs)

    return run


def register_admission(group, prefix=""):
    for name, command in group.commands.items():
        path = f"{prefix} {name}".strip()
        if command is guidance:
            continue
        if isinstance(command, click.Group):
            register_admission(command, path)
        elif command.callback is not None and path not in READ_ONLY:
            command.callback = protect(command.callback)
