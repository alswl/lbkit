"""Agent binding, transport and wait routes."""

import click

from logbook_cli.commands.agent_herdr import herdr_agent
from logbook_cli.commands.agent_monitoring import (
    answer_commands,
    event_commands,
    observation_commands,
)
from logbook_cli.commands.agent_orca import orca_agent
from logbook_cli.commands.common import (
    BASIS,
    DISPATCH_ID,
    DOCUMENT_TOKEN,
    DRY_RUN,
    INPUT,
    JSON,
    LOG,
    ROOT,
    THINKING,
    TOKEN,
    finish,
    options,
    resolve_root,
    route,
)
from logbook_cli.services import agent_wait, agents


@click.group()
@ROOT
def agent(root):
    """Bind sessions, observe runtime, and perform guarded transport actions."""


agent.add_command(herdr_agent)
agent.add_command(orca_agent)
agent.add_command(observation_commands)
agent.add_command(event_commands)
agent.add_command(answer_commands)


@agent.command("wait")
@options(
    ROOT,
    click.option("--input-file"),
    click.option("--log"),
    click.option("--operation-id", help="Wait for an Orca notification receipt."),
    click.option(
        "--business",
        type=click.Choice(["started", "result"]),
        help="Wait for an attributed Orca business event.",
    ),
    click.option("--expect-version", "token"),
    click.option("--stream", is_flag=True),
    DRY_RUN,
    click.option("--timeout", type=float, required=True),
    JSON,
)
def wait_command(
    root, input_file, log, operation_id, business, token, stream, dry_run, timeout, json
):
    if operation_id is not None:
        from logbook_cli.services import orca_delivery

        if not log or not token or input_file is not None or stream:
            raise click.UsageError("operation wait requires --log and --expect-version")
        finish(
            orca_delivery.wait_notification(
                resolve_root(root),
                log,
                operation_id,
                token,
                timeout,
                dry_run,
                business=business,
            ),
            json,
        )
        return
    if business:
        raise click.UsageError("--business requires --operation-id")
    result = agent_wait.wait(
        resolve_root(root), input_file, timeout, log, token, stream, dry_run
    )
    if stream and not dry_run:
        if result.code:
            raise click.exceptions.Exit(result.code)
    else:
        finish(result, json)


def register_transport():
    route(agent, "bind", agents.bind, LOG, THINKING, DISPATCH_ID, INPUT, TOKEN, DRY_RUN)
    route(
        agent,
        "inspect",
        agents.inspect,
        LOG,
        THINKING,
        DISPATCH_ID,
        click.option("--live", is_flag=True),
    )
    for action in ("send", "close"):
        extra = (
            (
                click.option("--message-file", required=True, metavar="FILE"),
                click.option("--operation-id", required=True),
                click.option(
                    "--expect-execution-version", "execution_token", required=True
                ),
            )
            if action == "send"
            else ()
        )
        route(
            agent,
            action,
            agents.control,
            LOG,
            THINKING,
            DISPATCH_ID,
            click.option("--expected-session", required=True),
            click.option("--expected-observation", required=True),
            *((BASIS,) if action == "close" else ()),
            DOCUMENT_TOKEN,
            DRY_RUN,
            *extra,
            action=action,
        )
