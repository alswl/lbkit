"""Assemble the public domain commands."""

import click

from logbook_cli.commands import (
    configuration,
    retro,
    task_coordination,
    task_lifecycle,
    tasks,
    workflows,
)
from logbook_cli.commands.agent import agent, register_transport
from logbook_cli.commands.agent_herdr import register_sessions
from logbook_cli.commands.agent_monitoring import monitoring
from logbook_cli.commands.dispatch import dispatch
from logbook_cli.commands.dispatch import register as register_dispatch
from logbook_cli.commands.log_routes import log
from logbook_cli.commands.skill import register as register_skill
from logbook_cli.commands.skill import skill

# Coordination precedes monitoring and the remaining agent transport routes.
task_coordination.register(log, agent, tasks.task)
agent.add_command(monitoring)


def register(app):
    app.add_command(log)
    app.add_command(dispatch)
    app.add_command(agent)
    app.add_command(skill)
    app.add_command(configuration.config)
    app.add_command(retro.retro, "feedback")

    task_lifecycle.register(tasks.task)
    register_dispatch()
    register_sessions()
    register_transport()
    register_skill()
    workflows.register_status()


def register_diagnostics(group):
    """Opt in at the leaf so Click retains normal argument validation."""
    from logbook_cli.commands.common import diagnostic_callback

    for command in group.commands.values():
        if isinstance(command, click.Group):
            register_diagnostics(command)
        elif {"log", "json"} <= {p.name for p in command.params} and command.callback:
            command.params.append(
                click.Option(
                    ["--diagnostics"],
                    is_flag=True,
                    help="Include recovery details with --json.",
                )
            )
            command.callback = diagnostic_callback(command.callback)
