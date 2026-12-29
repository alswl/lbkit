"""Dispatch and execution attempt routes."""

import click

from logbook_cli.commands.common import (
    BASIS,
    DISPATCH_ID,
    DOCUMENT_TOKEN,
    DRY_RUN,
    INPUT,
    LOG,
    ROOT,
    THINKING,
    TOKEN,
    route,
)
from logbook_cli.services import dispatches


@click.group()
@ROOT
def dispatch(root):
    """Record delegation and execution attempts independently of acceptance."""


def register():
    route(dispatch, "list", dispatches.show, LOG, THINKING)
    route(dispatch, "show", dispatches.show, LOG, THINKING, DISPATCH_ID)
    route(dispatch, "create", dispatches.create, LOG, THINKING, INPUT, TOKEN, DRY_RUN)
    route(
        dispatch,
        "set-status",
        dispatches.transition,
        LOG,
        THINKING,
        DISPATCH_ID,
        click.option(
            "--status", required=True, type=click.Choice(list(dispatches.TRANSITIONS))
        ),
        BASIS,
        DOCUMENT_TOKEN,
        DRY_RUN,
    )
    route(
        dispatch,
        "attempt",
        dispatches.attempt,
        LOG,
        THINKING,
        DISPATCH_ID,
        click.argument("attempt_id"),
        click.option(
            "--status",
            required=True,
            type=click.Choice(["started", "finished", "failed", "interrupted"]),
        ),
        BASIS,
        DOCUMENT_TOKEN,
        DRY_RUN,
    )
