"""Observation, event, answer and monitoring routes."""

import click

from logbook_cli.commands.common import DRY_RUN, INPUT, LOG, ROOT, TOKEN, route
from logbook_cli.services import agent_observation


@click.group("observation")
@ROOT
def observation_commands(root):
    """Configure and recover durable worker observation."""


route(observation_commands, "context", agent_observation.context, LOG)
route(
    observation_commands,
    "configure",
    agent_observation.configure,
    LOG,
    INPUT,
    TOKEN,
    DRY_RUN,
)


@click.group("event")
@ROOT
def event_commands(root):
    """Handle observed work independently of notification delivery."""


for action in ("defer", "resolve"):
    route(
        event_commands,
        action,
        agent_observation.event_action,
        LOG,
        click.argument("event_id"),
        click.option("--action-id", required=True),
        INPUT,
        TOKEN,
        DRY_RUN,
        action=action,
    )


@click.group("answer")
@ROOT
def answer_commands(root):
    """Submit, reconcile or prepare a correlated Answer attempt."""


for name, mode in (("submit", "adapter"), ("prepare", "external")):
    route(
        answer_commands,
        name,
        agent_observation.answer_submit,
        LOG,
        click.argument("event_id"),
        click.option("--operation-id", required=True),
        INPUT,
        TOKEN,
        DRY_RUN,
        mode=mode,
    )
route(
    answer_commands,
    "reconcile",
    agent_observation.answer_reconcile,
    LOG,
    click.argument("operation_id"),
    click.option("--input-file"),
    TOKEN,
    DRY_RUN,
)


@click.group("monitoring")
def monitoring():
    """Configure internal monitoring targets and inspect pending work."""


route(monitoring, "context", agent_observation.context, LOG)
route(monitoring, "configure", agent_observation.configure, LOG, INPUT, TOKEN, DRY_RUN)
