"""Observation, event, answer and monitoring routes."""

import click

from logbook_cli.commands.common import DRY_RUN, INPUT, LOG, ROOT, TOKEN, route
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.query_contract import supports_layout
from logbook_cli.services import (
    agent_observation,
    async_monitoring,
    monitoring_inbox,
    monitoring_wake,
)
from logbook_cli.services.common import load


@click.group("observation")
@ROOT
def observation_commands(root):
    """Configure and recover durable worker observation."""


def legacy_only(service):
    def checked(*, root, log, **options):
        if not supports_layout(load(root, log), unified=False):
            raise LbError(
                "retired Observation interface; use agent monitoring", EXIT_REFUSED
            )
        return service(root=root, log=log, **options)

    return checked


route(observation_commands, "context", legacy_only(agent_observation.context), LOG)
route(
    observation_commands,
    "configure",
    legacy_only(agent_observation.configure),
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
    """Configure monitoring, inspect pending work and manage post-turn admission."""


route(monitoring, "context", agent_observation.context, LOG)
route(monitoring, "configure", agent_observation.configure, LOG, INPUT, TOKEN, DRY_RUN)
route(
    monitoring,
    "status",
    async_monitoring.status,
    LOG,
    click.option(
        "--measure", is_flag=True, help="Read content-free live worker counters."
    ),
)
route(
    monitoring,
    "start",
    async_monitoring.lifecycle,
    LOG,
    TOKEN,
    click.option(
        "--delivery",
        type=click.Choice(["inbox", *monitoring_wake.CHANNELS]),
        help="Explicit delivery mode.",
    ),
    click.option(
        "--watch-policy", help="Per-session collection policy JSON under the root."
    ),
    click.option("--deadline-at", help="Optional absolute deadline with time zone."),
    click.option("--recipient-file", help="Authorized local Orca chat descriptor."),
    click.option(
        "--submission-probe",
        is_flag=True,
        help="Allow one submission without processing proof.",
    ),
    action="start",
)
for action in ("resume", "stop"):
    route(monitoring, action, async_monitoring.lifecycle, LOG, TOKEN, action=action)
route(
    monitoring,
    "receipt",
    monitoring_inbox.receipt,
    LOG,
    INPUT,
    TOKEN,
    click.option("--generation", type=click.IntRange(min=1), required=True),
)


route(monitoring, "wake-register", monitoring_wake.register, LOG, INPUT, TOKEN)
route(
    monitoring,
    "reconcile-capacity",
    async_monitoring.reconcile_capacity,
    LOG,
    INPUT,
    TOKEN,
    click.option("--generation", type=click.IntRange(min=1), required=True),
)
NOTICE = click.option("--notice-id", required=True)
route(
    monitoring,
    "wake-read",
    monitoring_wake.consume,
    LOG,
    click.argument("event_id"),
    NOTICE,
    TOKEN,
)
route(
    monitoring,
    "wake-action",
    monitoring_wake.consume,
    LOG,
    click.argument("event_id"),
    NOTICE,
    TOKEN,
    INPUT,
    click.option("--action-id", required=True),
    click.option("--target-id", required=True),
    click.option("--action", type=click.Choice(["defer", "resolve"]), required=True),
)
route(
    monitoring,
    "wake-retire",
    monitoring_wake.retire,
    LOG,
    click.argument("event_id"),
    NOTICE,
    TOKEN,
    click.option("--basis", required=True),
)
