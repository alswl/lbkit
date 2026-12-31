"""Register Task coordination, authority and transport routes."""

import click

from logbook_cli.commands.common import (
    BASIS,
    DRY_RUN,
    EXECUTION_TOKEN,
    INPUT,
    LOG,
    route,
)


def register(log, agent, task):
    from logbook_cli.services import run_ownership, self_check, transport
    from logbook_cli.services import task_coordination as service

    for action in ("claim", "transfer"):
        route(
            log,
            action,
            run_ownership.change,
            LOG,
            EXECUTION_TOKEN,
            BASIS,
            click.option("--signature-file"),
            DRY_RUN,
            transfer=action == "transfer",
        )

    route(agent, "self-check", self_check.send, LOG, INPUT, EXECUTION_TOKEN, DRY_RUN)

    from logbook_cli.services import managed_host, task_authority

    task_id = click.argument("task_id")

    route(task, "executor", task_authority.query, LOG, task_id)
    route(
        task,
        "local-edit",
        managed_host.local_edit,
        LOG,
        task_id,
        INPUT,
        click.option("--ownership-id", required=True),
    )
    route(
        task,
        "execution-check",
        task_authority.query,
        LOG,
        task_id,
        click.option("--actor"),
        click.option("--operation"),
        click.option("--repo", multiple=True),
        click.option(
            "--management-read",
            is_flag=True,
            help="Check coordination-record access with --actor captain --operation read.",
        ),
        check=True,
    )
    route(
        task,
        "authority-challenge",
        task_authority.record,
        LOG,
        task_id,
        INPUT,
        EXECUTION_TOKEN,
    )
    route(
        task,
        "authority-record",
        task_authority.record,
        LOG,
        task_id,
        INPUT,
        EXECUTION_TOKEN,
        click.option("--signature-file", required=True),
        DRY_RUN,
    )

    for name, action in [
        ("assign", "assign"),
        ("unassign", "unassign"),
        ("bind-execution", "bind"),
        ("result-source", "result-source"),
    ]:
        route(
            task,
            name,
            service.mutate,
            LOG,
            click.argument("task_id"),
            INPUT,
            EXECUTION_TOKEN,
            DRY_RUN,
            action=action,
        )

    @click.group("agent")
    def task_agent():
        """Inspect or send to the current Task execution binding."""

    task.add_command(task_agent)
    route(
        task_agent,
        "inspect",
        service.inspect,
        LOG,
        click.argument("task_id"),
        click.option("--binding-id", required=True),
    )
    route(
        task_agent,
        "send",
        transport.send_task,
        LOG,
        click.argument("task_id"),
        click.option("--binding-id", required=True),
        click.option("--operation-id", required=True),
        EXECUTION_TOKEN,
        click.option("--expected-session", required=True),
        click.option("--expected-observation", required=True),
        click.option("--message-file", required=True),
        DRY_RUN,
    )
