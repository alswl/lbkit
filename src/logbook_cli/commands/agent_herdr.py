"""Managed Herdr agent and bridge routes."""

import click

from logbook_cli.commands.common import (
    BASIS,
    EXECUTION_TOKEN,
    INPUT,
    JSON,
    LOG,
    ROOT,
    finish,
    options,
    resolve_root,
    route,
)
from logbook_cli.services import herdr_capacity, herdr_sessions
from logbook_cli.services.common import Result


@click.group("herdr")
@ROOT
def herdr_agent(root):
    """Provision native Herdr sessions and close explicitly owned panes."""


@herdr_agent.command("find")
@options(click.option("--pane-id", required=True), JSON)
def herdr_find(pane_id, json):
    """Resolve one exact pane on the calling managed Herdr server."""
    from logbook_cli.document import EXIT_REFUSED, LbError
    from logbook_cli.services import captain_handoff, run_ownership

    caller = run_ownership.caller()
    pane, identity = captain_handoff.live_agent(caller["server"], pane_id)
    if not pane.get("workspace_id") or not pane.get("tab_id"):
        raise LbError("Herdr pane placement unavailable", EXIT_REFUSED)
    finish(
        Result(
            {
                "machine": "local",
                "adapter": "herdr",
                "session_id": identity["session_id"],
                "runtime_locator": {
                    "server": caller["server"],
                    "pane_id": pane_id,
                    "workspace_id": pane["workspace_id"],
                    "tab_id": pane["tab_id"],
                    "agent_id": identity["agent_id"],
                },
            }
        ),
        json,
    )


@herdr_agent.command("bridge-serve")
@options(
    ROOT,
    LOG,
    click.argument("task_id"),
    INPUT,
    EXECUTION_TOKEN,
    click.option("--binding-id", required=True),
    click.option("--lifetime", type=click.IntRange(1, 600), default=180),
)
def herdr_bridge_serve(
    root, log, task_id, input_file, execution_token, binding_id, lifetime
):
    """Authorize one fixed Orca-to-Herdr Task operation until expiry."""
    import json
    from pathlib import Path

    from logbook_cli.document import EXIT_REFUSED, LbError, safe_path
    from logbook_cli.services import captain_handoff, herdr_bridge

    base = Path(resolve_root(root)).resolve()
    try:
        payload = json.loads(
            safe_path(base, input_file, field="--input-file").read_bytes()
        )
    except ValueError as exc:
        raise LbError("Herdr bridge grant must be JSON", EXIT_REFUSED) from exc
    with captain_handoff.admission():
        bridge = herdr_bridge.Bridge(
            base, log, task_id, binding_id, execution_token, payload
        )
    herdr_bridge.serve(bridge, lifetime, lambda value: click.echo(json.dumps(value)))


@herdr_agent.command("bridge-pickup")
@options(
    ROOT,
    LOG,
    click.argument("task_id"),
    click.option("--operation-id", required=True),
    click.option("--recover", is_flag=True),
    JSON,
)
def herdr_bridge_pickup(root, log, task_id, operation_id, recover, json):
    """Receive the fixed instruction from its original native Herdr turn."""
    from logbook_cli.services import herdr_pickup

    finish(
        Result(
            herdr_pickup.pickup(resolve_root(root), log, task_id, operation_id, recover)
        ),
        json,
    )


@herdr_agent.command("bridge-revoke")
@options(
    ROOT,
    LOG,
    click.argument("task_id"),
    click.option("--operation-id", required=True),
    EXECUTION_TOKEN,
    BASIS,
    JSON,
)
def herdr_bridge_revoke(root, log, task_id, operation_id, execution_token, basis, json):
    """Permanently revoke one submitted, unclaimed Herdr bridge wake."""
    from logbook_cli.services import herdr_pickup

    finish(
        Result(
            herdr_pickup.revoke(
                resolve_root(root),
                log,
                task_id,
                operation_id,
                execution_token,
                basis,
            )
        ),
        json,
    )


@herdr_agent.command("bridge-ready")
@options(
    ROOT,
    LOG,
    click.argument("task_id"),
    click.option("--binding-id", required=True),
    click.option(
        "--ready-text", help="Exact completed native assistant readiness response."
    ),
    JSON,
)
def herdr_bridge_ready(root, log, task_id, binding_id, ready_text, json):
    """Verify readiness from the bound native Codex journal."""
    from logbook_cli.services import herdr_pickup

    finish(
        Result(
            herdr_pickup.ready(resolve_root(root), log, task_id, binding_id, ready_text)
        ),
        json,
    )


@herdr_agent.command("bridge-receipt")
@options(click.option("--grant-id", required=True), JSON)
def herdr_bridge_receipt(grant_id, json):
    """Read the original continuation receipt without sending again."""
    from logbook_cli.services import herdr_bridge

    finish(Result(herdr_bridge.resume_status(grant_id)), json)


def register_sessions():
    route(herdr_agent, "open", herdr_sessions.session_operation, INPUT, action="open")
    route(herdr_agent, "capacity", herdr_capacity.report, click.option("--machine"))
    route(
        herdr_agent,
        "reconcile-capacity",
        herdr_capacity.reconcile,
        click.argument("operation"),
        click.option("--machine", default="local"),
        click.option("--pane"),
        click.option("--not-created", is_flag=True),
        click.option("--released", is_flag=True),
        click.option("--decision", required=True),
    )
    route(
        herdr_agent,
        "close-session",
        herdr_sessions.session_operation,
        INPUT,
        action="close",
    )
