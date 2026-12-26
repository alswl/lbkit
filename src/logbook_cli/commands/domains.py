"""Object-oriented command routes with atomic service operations."""

import click

from logbook_cli.commands import (
    configuration,
    links,
    logbook,
    retro,
    run,
    skills,
    tasks,
    workflows,
)
from logbook_cli.commands.common import (
    CONFIRMED,
    DOCUMENT_TOKEN,
    DRY_RUN,
    JSON,
    LOG,
    ROOT,
    STAGE,
    TASK,
    TOKEN,
    finish,
    options,
    resolve_root,
)
from logbook_cli.services import (
    agent_observation,
    agent_wait,
    agents,
    dispatches,
    execution,
    herdr_capacity,
    herdr_sessions,
    skill_capabilities,
    task_lifecycle,
)
from logbook_cli.services import workflows as workflow_service
from logbook_cli.services.common import Result

INPUT = click.option(
    "--input-file",
    required=True,
    metavar="FILE",
    help="JSON input file inside the repository root.",
)
BASIS = click.option(
    "--basis",
    required=True,
    help="Evidence or explicit decision authorizing this transition.",
)
THINKING = click.option(
    "--thinking",
    required=True,
    metavar="FILE",
    help="Bound Thinking file; --expect-version refers to this file.",
)
ID = click.argument("dispatch_id")


def route(group, name, service, *parameters, **fixed):
    """Adapt shared CLI options to a service without adding orchestration."""

    def callback(root, json, **kwargs):
        if group.name == "observation":
            from logbook_cli.document import EXIT_REFUSED, LbError
            from logbook_cli.services.common import load

            if load(resolve_root(root), kwargs["log"]).markdown_authority:
                raise LbError(
                    "retired Observation interface; use agent monitoring", EXIT_REFUSED
                )
        result = service(root=resolve_root(root), **kwargs, **fixed)
        finish(result if isinstance(result, Result) else Result(result), json)

    callback.__name__ = name.replace("-", "_")
    group.command(name)(options(ROOT, *parameters, JSON)(callback))


@click.group("log")
@ROOT
def log(root):
    """Inspect and maintain a logbook and its derived reports."""


logbook.register(log)
log.add_command(links.link, "links")
log.add_command(run.run, "events")


@log.command("create")
@options(
    ROOT,
    click.argument("output"),
    click.option("--from-workflow", "name", required=True),
    INPUT,
    TOKEN,
    DRY_RUN,
    JSON,
)
@click.option("--pair", is_flag=True)
@click.option("--expect-preview")
@click.option("--recovery-dir")
def create_log(
    root,
    output,
    name,
    input_file,
    token,
    dry_run,
    json,
    pair,
    expect_preview,
    recovery_dir,
):
    if not pair and (expect_preview or recovery_dir):
        raise click.UsageError("preview and recovery options require --pair")
    finish(
        workflow_service.instantiate(
            resolve_root(root),
            name,
            input_file,
            token,
            output,
            dry_run,
            pair=pair,
            preview=expect_preview,
            recovery_dir=recovery_dir,
        ),
        json,
    )


@log.command("report")
@options(
    ROOT,
    LOG,
    run.THINKING,
    run.RUN_ID,
    run.SCOPE,
    click.option(
        "--view", type=click.Choice(["closeout", "metrics"]), default="closeout"
    ),
    JSON,
)
def report(root, log, thinking, run_id, scope, view, json):
    from logbook_cli.services import closeout

    result = getattr(closeout, view)(resolve_root(root), log, thinking, run_id, scope)
    finish(result if isinstance(result, Result) else Result(result), json, view)


@click.group()
@ROOT
def dispatch(root):
    """Record delegation and execution attempts independently of acceptance."""


@click.group()
@ROOT
def agent(root):
    """Bind sessions, observe runtime, and perform guarded transport actions."""


@agent.group("herdr")
@ROOT
def herdr_agent(root):
    """Provision native Herdr sessions and close explicitly owned panes."""


@agent.group("orca")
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
        orca.configured_executable(resolve_root(root)), session_id, worktree_id, working_directory,
    )
    finish(Result(target), json)


@agent.group("observation")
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


@agent.group("event")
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


@agent.group("answer")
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


@agent.command("wait")
@options(
    ROOT,
    click.option("--input-file"),
    click.option("--log"),
    click.option("--operation-id", help="Wait for an Orca notification receipt."),
    click.option("--business", type=click.Choice(["started", "result"]),
                 help="Wait for an attributed Orca business event."),
    click.option("--expect-version", "token"),
    click.option("--stream", is_flag=True),
    DRY_RUN,
    click.option("--timeout", type=float, required=True),
    JSON,
)
def wait_command(root, input_file, log, operation_id, business, token, stream, dry_run, timeout, json):
    if operation_id is not None:
        from logbook_cli.services import orca_delivery

        if not log or not token or input_file is not None or stream:
            raise click.UsageError("operation wait requires --log and --expect-version")
        finish(orca_delivery.wait_notification(
            resolve_root(root), log, operation_id, token, timeout, dry_run, business=business
        ), json)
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


@click.group("skill")
@ROOT
def skill(root):
    """Inspect definitions, conservative readiness, and attributed usage."""


@click.group("execution")
def execution_commands():
    """Record attributed execution facts and inspect delegation constraints."""


log.add_command(execution_commands)
route(execution_commands, "context", execution.context, LOG)
route(execution_commands, "record", execution.record, LOG, INPUT, TOKEN, DRY_RUN)


def register(app):
    from logbook_cli.services import tasks as task_service

    app.add_command(log)
    app.add_command(dispatch)
    app.add_command(agent)
    app.add_command(skill)
    app.add_command(configuration.config)
    skill.add_command(skills.extract, "extract")
    skill.add_command(skills.usage, "history")
    app.add_command(retro.retro, "feedback")
    route(
        tasks.task,
        "identify",
        task_lifecycle.identify,
        LOG,
        STAGE,
        TASK,
        click.option("--task-id"),
        DOCUMENT_TOKEN,
        DRY_RUN,
    )
    route(tasks.task, "show", task_lifecycle.show, LOG, click.argument("task_id"))
    route(
        tasks.task, "depends", task_service.depends, LOG,
        click.option("--task-id", required=True), INPUT,
        click.option("--expect-route", required=True), DRY_RUN,
    )
    route(tasks.task, "migrate", task_lifecycle.migrate, LOG, DOCUMENT_TOKEN, DRY_RUN)
    for action in ("complete", "pause", "resume", "block", "unblock"):
        route(
            tasks.task,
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
            tasks.task,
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
    route(dispatch, "list", dispatches.show, LOG, THINKING)
    route(dispatch, "show", dispatches.show, LOG, THINKING, ID)
    route(dispatch, "create", dispatches.create, LOG, THINKING, INPUT, TOKEN, DRY_RUN)
    route(
        dispatch,
        "set-status",
        dispatches.transition,
        LOG,
        THINKING,
        ID,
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
        ID,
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
    route(agent, "bind", agents.bind, LOG, THINKING, ID, INPUT, TOKEN, DRY_RUN)
    route(
        agent,
        "inspect",
        agents.inspect,
        LOG,
        THINKING,
        ID,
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
            ID,
            click.option("--expected-session", required=True),
            click.option("--expected-observation", required=True),
            *((BASIS,) if action == "close" else ()),
            DOCUMENT_TOKEN,
            DRY_RUN,
            *extra,
            action=action,
        )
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
            "--expect-version", "token", required=True,
            help="Current Thinking version_token returned by skill usage.",
        ),
        DRY_RUN,
    )
    route(
        workflows.workflow,
        "set-status",
        workflow_service.set_status,
        click.argument("name"),
        click.option(
            "--status",
            required=True,
            type=click.Choice(["draft", "available", "deprecated", "retired"]),
        ),
        BASIS,
        DOCUMENT_TOKEN,
        DRY_RUN,
    )


EXECUTION_TOKEN = click.option(
    "--expect-execution-version", "execution_token", required=True
)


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
    finish(Result({
        "machine": "local", "adapter": "herdr", "session_id": identity["session_id"],
        "runtime_locator": {
            "server": caller["server"], "pane_id": pane_id,
            "workspace_id": pane["workspace_id"], "tab_id": pane["tab_id"],
            "agent_id": identity["agent_id"],
        },
    }), json)


@herdr_agent.command("bridge-serve")
@options(ROOT, LOG, click.argument("task_id"), INPUT, EXECUTION_TOKEN,
         click.option("--binding-id", required=True),
         click.option("--lifetime", type=click.IntRange(1, 600), default=180))
def herdr_bridge_serve(root, log, task_id, input_file, execution_token, binding_id, lifetime):
    """Authorize one fixed Orca-to-Herdr Task operation until expiry."""
    import json
    from pathlib import Path

    from logbook_cli.document import EXIT_REFUSED, LbError, safe_path
    from logbook_cli.services import captain_handoff, herdr_bridge

    base = Path(resolve_root(root)).resolve()
    try:
        payload = json.loads(safe_path(base, input_file, field="--input-file").read_bytes())
    except ValueError as exc:
        raise LbError("Herdr bridge grant must be JSON", EXIT_REFUSED) from exc
    with captain_handoff.admission():
        bridge = herdr_bridge.Bridge(base, log, task_id, binding_id, execution_token, payload)
    herdr_bridge.serve(bridge, lifetime, lambda value: click.echo(json.dumps(value)))


@herdr_agent.command("bridge-pickup")
@options(
    ROOT, LOG, click.argument("task_id"), click.option("--operation-id", required=True),
    click.option("--recover", is_flag=True), JSON,
)
def herdr_bridge_pickup(root, log, task_id, operation_id, recover, json):
    """Receive the fixed instruction from its original native Herdr turn."""
    from logbook_cli.services import herdr_pickup

    finish(Result(herdr_pickup.pickup(resolve_root(root), log, task_id, operation_id, recover)), json)


@herdr_agent.command("bridge-revoke")
@options(
    ROOT, LOG, click.argument("task_id"), click.option("--operation-id", required=True),
    EXECUTION_TOKEN, BASIS, JSON,
)
def herdr_bridge_revoke(root, log, task_id, operation_id, execution_token, basis, json):
    """Permanently revoke one submitted, unclaimed Herdr bridge wake."""
    from logbook_cli.services import herdr_pickup

    finish(Result(herdr_pickup.revoke(
        resolve_root(root), log, task_id, operation_id, execution_token, basis,
    )), json)


@herdr_agent.command("bridge-ready")
@options(ROOT, LOG, click.argument("task_id"), click.option("--binding-id", required=True),
         click.option("--ready-text", help="Exact completed native assistant readiness response."), JSON)
def herdr_bridge_ready(root, log, task_id, binding_id, ready_text, json):
    """Verify readiness from the bound native Codex journal."""
    from logbook_cli.services import herdr_pickup

    finish(Result(herdr_pickup.ready(resolve_root(root), log, task_id, binding_id, ready_text)), json)


@herdr_agent.command("bridge-receipt")
@options(click.option("--grant-id", required=True), JSON)
def herdr_bridge_receipt(grant_id, json):
    """Read the original continuation receipt without sending again."""
    from logbook_cli.services import herdr_bridge

    finish(Result(herdr_bridge.resume_status(grant_id)), json)


@orca_agent.command("herdr-bridge")
@options(
    click.argument("endpoint"),
    click.argument("action", type=click.Choice(["prepare", "authorize", "inspect", "send", "status", "wait", "stop"])),
    click.option("--challenge"), JSON,
)
def orca_herdr_bridge(endpoint, action, challenge, json):
    """Use a scoped bridge from its authorized Orca session."""
    from logbook_cli.services import herdr_bridge

    finish(Result(herdr_bridge.client(endpoint, action, challenge)), json)


def register_orca_lifecycle():
    from logbook_cli.services import orca_claim, orca_lifecycle

    route(
        orca_agent, "launch", orca_lifecycle.launch, LOG,
        click.option("--agent", help="Configured lbkit agent ID."),
        click.option("--worktree-id", required=True),
        click.option("--working-directory", required=True),
        click.option("--operation-id", required=True),
        EXECUTION_TOKEN, DRY_RUN, click.option("--retry-launch", is_flag=True),
    )
    route(
        orca_agent, "launch-status", orca_lifecycle.launch_status, LOG,
        click.option("--operation-id", required=True),
    )
    def notice_options():
        return (
            click.option("--notice", required=True),
            click.option("--message-id", required=True),
        )

    route(
        orca_agent, "claim-context", orca_claim.context, LOG, *notice_options(),
        click.option("--timeout", type=click.FloatRange(0, 60), default=30,
                     help="Wait for the same notice's receipt to be published."),
    )
    route(
        orca_agent, "claim-prepare", orca_claim.prepare, LOG, *notice_options(),
        EXECUTION_TOKEN, click.option("--anchor-pid", type=int, help="Override automatic persistent ancestor selection."),
        result_file=None,
    )
    route(
        orca_agent, "claim", orca_claim.receive, LOG, *notice_options(),
        EXECUTION_TOKEN, click.option("--challenge", required=True), result_file=None,
    )
    route(
        orca_agent, "claim-recover", orca_claim.recover, LOG, *notice_options(),
        EXECUTION_TOKEN, click.option("--challenge", required=True),
    )
    route(
        orca_agent, "result-prepare", orca_claim.prepare, LOG, *notice_options(),
        EXECUTION_TOKEN, click.option("--anchor-pid", type=int, help="Override automatic persistent ancestor selection."),
        click.option("--result-file", required=True),
    )
    route(
        orca_agent, "result", orca_claim.receive, LOG, *notice_options(),
        EXECUTION_TOKEN, click.option("--challenge", required=True),
        click.option("--result-file", required=True),
    )
    route(
        orca_agent, "release", orca_lifecycle.release, LOG,
        click.argument("task_id"), click.option("--binding-id", required=True),
        EXECUTION_TOKEN, DRY_RUN,
    )


register_orca_lifecycle()


def register_task_coordination():
    from logbook_cli.services import run_ownership, self_check, transport
    from logbook_cli.services import task_coordination as service

    for action in ("claim", "transfer"):
        route(
            log, action, run_ownership.change, LOG, EXECUTION_TOKEN, BASIS,
            click.option("--signature-file"), DRY_RUN, transfer=action == "transfer",
        )

    route(agent, "self-check", self_check.send, LOG, INPUT, EXECUTION_TOKEN, DRY_RUN)

    from logbook_cli.services import task_authority

    task_id = click.argument("task_id")
    route(tasks.task, "executor", task_authority.query, LOG, task_id)
    route(
        tasks.task, "execution-check", task_authority.query, LOG, task_id,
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
        tasks.task, "authority-challenge", task_authority.record, LOG, task_id,
        INPUT, EXECUTION_TOKEN,
    )
    route(
        tasks.task, "authority-record", task_authority.record, LOG, task_id,
        INPUT, EXECUTION_TOKEN, click.option("--signature-file", required=True), DRY_RUN,
    )

    for name, action in [
        ("assign", "assign"),
        ("unassign", "unassign"),
        ("bind-execution", "bind"),
        ("result-source", "result-source"),
    ]:
        route(
            tasks.task,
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

    tasks.task.add_command(task_agent)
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


register_task_coordination()


@click.group("monitoring")
def monitoring():
    """Configure internal monitoring targets and inspect pending work."""


agent.add_command(monitoring)
route(monitoring, "context", agent_observation.context, LOG)
route(monitoring, "configure", agent_observation.configure, LOG, INPUT, TOKEN, DRY_RUN)


def register_diagnostics(group):
    """Opt in at the leaf so Click retains normal argument validation."""
    from logbook_cli.commands.common import diagnostic_callback

    for command in group.commands.values():
        if isinstance(command,click.Group):
            register_diagnostics(command)
        elif {"log","json"} <= {p.name for p in command.params} and command.callback:
            command.params.append(click.Option(["--diagnostics"],is_flag=True,help="Include recovery details with --json."))
            command.callback = diagnostic_callback(command.callback)
