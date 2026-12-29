"""Orca session, bridge and lifecycle routes."""

import click

from logbook_cli.commands.common import (
    DRY_RUN,
    EXECUTION_TOKEN,
    JSON,
    LOG,
    ROOT,
    finish,
    options,
    resolve_root,
    route,
)
from logbook_cli.services.common import Result


@click.group("orca")
def orca_agent():
    """Manage local Orca execution seats."""


@orca_agent.command("find")
@click.option("--session-id", required=True)
@click.option("--worktree-id", required=True)
@click.option("--working-directory", required=True)
@ROOT
@JSON
def orca_find(session_id, worktree_id, working_directory, root, json):
    """Resolve an explicit Orca session and verify its worktree and address."""
    from logbook_cli.adapters import orca

    target = orca.locate(
        orca.configured_executable(resolve_root(root)),
        session_id,
        worktree_id,
        working_directory,
    )
    finish(Result(target), json)


@orca_agent.command("herdr-bridge")
@options(
    click.argument("endpoint"),
    click.argument(
        "action",
        type=click.Choice(
            ["prepare", "authorize", "inspect", "send", "status", "wait", "stop"]
        ),
    ),
    click.option("--challenge"),
    JSON,
)
def orca_herdr_bridge(endpoint, action, challenge, json):
    """Use a scoped bridge from its authorized Orca session."""
    from logbook_cli.services import herdr_bridge

    finish(Result(herdr_bridge.client(endpoint, action, challenge)), json)


def register_orca_lifecycle():
    from logbook_cli.services import orca_claim, orca_lifecycle

    route(
        orca_agent,
        "launch",
        orca_lifecycle.launch,
        LOG,
        click.option("--agent", help="Configured lbkit agent ID."),
        click.option("--worktree-id", required=True),
        click.option("--working-directory", required=True),
        click.option("--operation-id", required=True),
        EXECUTION_TOKEN,
        DRY_RUN,
        click.option("--retry-launch", is_flag=True),
    )
    route(
        orca_agent,
        "launch-status",
        orca_lifecycle.launch_status,
        LOG,
        click.option("--operation-id", required=True),
    )

    def notice_options():
        return (
            click.option("--notice", required=True),
            click.option("--message-id", required=True),
        )

    route(
        orca_agent,
        "claim-context",
        orca_claim.context,
        LOG,
        *notice_options(),
        click.option(
            "--timeout",
            type=click.FloatRange(0, 60),
            default=30,
            help="Wait for the same notice's receipt to be published.",
        ),
    )
    route(
        orca_agent,
        "claim-prepare",
        orca_claim.prepare,
        LOG,
        *notice_options(),
        EXECUTION_TOKEN,
        click.option(
            "--anchor-pid",
            type=int,
            help="Override automatic persistent ancestor selection.",
        ),
        result_file=None,
    )
    route(
        orca_agent,
        "claim",
        orca_claim.receive,
        LOG,
        *notice_options(),
        EXECUTION_TOKEN,
        click.option("--challenge", required=True),
        result_file=None,
    )
    route(
        orca_agent,
        "claim-recover",
        orca_claim.recover,
        LOG,
        *notice_options(),
        EXECUTION_TOKEN,
        click.option("--challenge", required=True),
    )
    route(
        orca_agent,
        "result-prepare",
        orca_claim.prepare,
        LOG,
        *notice_options(),
        EXECUTION_TOKEN,
        click.option(
            "--anchor-pid",
            type=int,
            help="Override automatic persistent ancestor selection.",
        ),
        click.option("--result-file", required=True),
    )
    route(
        orca_agent,
        "result",
        orca_claim.receive,
        LOG,
        *notice_options(),
        EXECUTION_TOKEN,
        click.option("--challenge", required=True),
        click.option("--result-file", required=True),
    )
    route(
        orca_agent,
        "release",
        orca_lifecycle.release,
        LOG,
        click.argument("task_id"),
        click.option("--binding-id", required=True),
        EXECUTION_TOKEN,
        DRY_RUN,
    )


register_orca_lifecycle()
