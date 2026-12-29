"""Task identity, dependencies and lifecycle routes."""

import click

from logbook_cli.commands.common import (
    BASIS,
    CONFIRMED,
    DOCUMENT_TOKEN,
    DRY_RUN,
    INPUT,
    LOG,
    STAGE,
    TASK,
    route,
)
from logbook_cli.services import task_lifecycle
from logbook_cli.services import tasks as task_service


def register(task):
    route(
        task,
        "identify",
        task_lifecycle.identify,
        LOG,
        STAGE,
        TASK,
        click.option("--task-id"),
        DOCUMENT_TOKEN,
        DRY_RUN,
    )
    route(task, "show", task_lifecycle.show, LOG, click.argument("task_id"))
    route(
        task,
        "depends",
        task_service.depends,
        LOG,
        click.option("--task-id", required=True),
        INPUT,
        click.option("--expect-route", required=True),
        DRY_RUN,
    )
    route(task, "migrate", task_lifecycle.migrate, LOG, DOCUMENT_TOKEN, DRY_RUN)
    for action in ("complete", "pause", "resume", "block", "unblock"):
        route(
            task,
            action,
            task_lifecycle.semantic_transition,
            LOG,
            click.argument("task_id"),
            BASIS,
            DOCUMENT_TOKEN,
            DRY_RUN,
            CONFIRMED,
            click.option("--reason"),
            click.option("--to", type=click.Choice(["pending", "active"])),
            action=action,
        )
    for action in ("start", "record-result", "accept", "cancel", "reopen"):
        extra = (
            (INPUT,)
            if action == "record-result"
            else (click.option("--candidate", required=True),)
            if action == "accept"
            else ()
        )
        route(
            task,
            action,
            task_lifecycle.transition,
            LOG,
            click.argument("task_id"),
            BASIS,
            DOCUMENT_TOKEN,
            DRY_RUN,
            CONFIRMED,
            *extra,
            action=action,
        )
