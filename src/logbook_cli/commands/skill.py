"""Skill definition, readiness and usage routes."""

import click

from logbook_cli.commands import skills
from logbook_cli.commands.common import DRY_RUN, LOG, ROOT, THINKING, route
from logbook_cli.services import skill_capabilities


@click.group("skill")
@ROOT
def skill(root):
    """Inspect definitions, conservative readiness, and attributed usage."""


def register():
    skill.add_command(skills.extract, "extract")
    skill.add_command(skills.usage, "history")
    route(skill, "list", skill_capabilities.catalog)
    route(skill, "show", skill_capabilities.definition, click.argument("name"))
    route(
        skill,
        "verify-execution",
        skill_capabilities.execution_definitions,
        click.option("--repository", required=True),
        click.argument("names", nargs=-1, required=True),
    )
    route(
        skill,
        "check",
        skill_capabilities.readiness,
        click.argument("name"),
        click.option("--command", "commands", multiple=True),
    )
    route(skill, "usage", skill_capabilities.usage, LOG, THINKING)
    route(
        skill,
        "record-usage",
        skill_capabilities.record_usage,
        LOG,
        THINKING,
        click.option(
            "--input-file",
            required=True,
            metavar="FILE",
            help=(
                "One usage JSON object inside root: id, task_id, skill, state, "
                "outcome, basis, at. For several returns, record each separately "
                "using the returned Thinking token; arrays are not accepted."
            ),
        ),
        click.option(
            "--expect-version",
            "token",
            required=True,
            help="Current Thinking version_token returned by skill usage.",
        ),
        DRY_RUN,
    )
