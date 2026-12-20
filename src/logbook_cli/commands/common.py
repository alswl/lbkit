"""Shared Click options and output dispatch."""

import click

from logbook_cli.render import render
from logbook_cli.services.common import Result, SnapshotChanged

ROOT = click.option(
    "--root",
    default=None,
    metavar="DIR",
    help="Repository root (default: current directory).",
)
JSON = click.option("--json", is_flag=True, help="Emit machine-readable JSON.")
PROJECTS = click.option(
    "--projects-dir",
    default="projects",
    metavar="PATH",
    help="Project collection relative to --root.",
)
LOG = click.argument("log")
DRY_RUN = click.option("--dry-run", is_flag=True, help="Preview without writing.")
CONFIRMED = click.option(
    "--confirmed",
    is_flag=True,
    help="The human explicitly confirmed this specific task change.",
)
TOKEN = click.option(
    "--expect-version",
    "token",
    required=True,
    help="version_token of the file being changed.",
)
STAGE = click.option(
    "--stage", required=True, help="Exact stage title without status marker."
)
TASK = click.option("--task", required=True, help="Exact task text.")
TEXT = click.option("--text", required=True, help="One-line text.")
DECISION = click.option(
    "--decision", required=True, help="Source of the human decision."
)


def options(*decorators):
    def apply(function):
        for decorator in reversed(decorators):
            function = decorator(function)
        return function

    return apply


def resolve_root(root: str | None) -> str:
    if root is not None:
        return root
    ctx = click.get_current_context().parent
    while ctx is not None:
        if ctx.params.get("root") is not None:
            return ctx.params["root"]
        ctx = ctx.parent
    return "."


def finish(result: Result, json: bool, view: str = "default") -> None:
    ctx = click.get_current_context(silent=True)
    if ctx and json and ctx.meta.get("diagnostics"):
        result = diagnostic_result(ctx, result)
    render(result, json, view)
    if result.code:
        raise click.exceptions.Exit(result.code)


DOCUMENT_TOKEN = click.option(
    "--expect-version",
    "token",
    default=None,
    hidden=True,
    help="Retired document token; new runs use explicit sync-state.",
)


def query_scope(doc, *, task_id=None, route_ref=None):
    identity = doc.metadata.get("document", {}).get("identity", {})
    return {
        "log_path": doc.path.relative_to(doc.root).as_posix(),
        "run_id": identity.get("uuid") if doc.markdown_authority else None,
        "route_ref": route_ref,
        "task_id": task_id,
    }


def write_requirements(doc):
    """Context to refresh before a write. A query never grants permission."""
    return {
        "document": {
            "expect_version": not doc.markdown_authority,
            "sync_required": doc.markdown_authority,
            "context": "log context",
            "source": None if doc.markdown_authority else "version_token",
        },
        "execution": {
            "expect_version": True,
            "context": "log context",
            "source": "execution.version_token",
        },
        "monitoring": {
            "expect_version": True,
            "context": "agent observation context",
            "source": "version_token",
        },
    }


def query_gap(
    code, target, *, owner=None, clear_when=None, retry_safe=None, next_action=None
):
    return {
        "code": code,
        "object": target,
        "owner": owner,
        "clear_when": clear_when,
        "retry_safe": False if code == "unknown_delivery" else retry_safe,
        "next_action": next_action,
    }


def query_result(*, scope, decision, sources, gaps, text, **fields):
    """Opt-in envelope. Existing commands still finish their original Result."""
    return Result(
        {
            **fields,
            "scope": scope,
            "decision": decision,
            "sources": sources,
            "gaps": gaps,
        },
        text=text.rstrip() + "\n",
    )


def query_error(error, *, scope=None, effects=None, unknown_delivery=False):
    """Preserve exit status without echoing raw paths, messages or credentials."""
    code = (
        "unknown_delivery"
        if unknown_delivery
        else {
            2: "invalid_input",
            3: "missing_or_ambiguous",
            4: "refused",
            5: "denied",
        }.get(error.code, "failed")
    )
    if not unknown_delivery and isinstance(error, SnapshotChanged):
        code = "inconsistent_snapshot"
    if error.code == 3 and error.message in {
        "duplicate_identity",
        "invalid_identity",
        "missing_identity",
    }:
        code = error.message
    return Result(
        {
            "scope": scope,
            "error": code,
            "effects": effects,
            "gaps": [query_gap(code, scope)],
        },
        code=error.code,
        text=f"{code}\n",
    )


def refusal(message, code):
    """Classify the refusal without forwarding private transport text."""
    from logbook_cli.services.transport import BuildRefusal

    if isinstance(message, BuildRefusal):
        sender, recipient = message.sender, message.recipient
        known = all(v.version and v.implementation for v in (sender, recipient))
        return {
            **query_gap(
                "build_mismatch" if known else "build_unknown",
                "dispatch",
                owner="Captain",
                clear_when="Verify matching versions and implementations on both launchers.",
                retry_safe=False,
                next_action="verify_launcher_builds",
            ),
            "sender": sender._asdict(),
            "recipient": recipient._asdict(),
        }
    reason = str(message).lower().replace("_", " ")
    if any(
        x in reason
        for x in (
            "unknown delivery",
            "delivery unknown",
            "delivery unresolved",
            "outcome unknown",
            "reconcile",
            "without resend",
            "delivery is unknown",
            "unresolved operation",
        )
    ):
        kind, action, condition = (
            "unknown_delivery",
            "reconcile_original_operation",
            "Verify the original effect before any further action.",
        )
    elif any(
        x in reason
        for x in (
            "version",
            "token differs",
            "changed during",
            "stale",
            "reread context",
        )
    ):
        kind, action, condition = (
            "version_conflict",
            "reread_context",
            "Refresh the affected version and review intervening changes.",
        )
    elif any(
        x in reason
        for x in ("duplicate task", "unknown task id", "ambiguous", "orphaned")
    ):
        kind, action, condition = (
            "identity_gap",
            "verify_identity",
            "Resolve a unique Task ID.",
        )
    elif code in (4, 5) and any(
        x in reason
        for x in (
            "authoriz",
            "permission",
            "coordinator",
            "grant",
            "denied",
            "confirmed",
            "delegat",
            "takeover",
            "guidance",
            "role",
            "authority",
            "mismatch",
            "unverified",
            "forbidden",
            "not allowed",
        )
    ):
        kind, action, condition = (
            "authorization_required",
            "verify_authorization",
            "Verify current authority and identity for this operation.",
        )
    else:
        kind, action, condition = (
            "refused",
            "inspect_context",
            "Resolve the refusal before retrying.",
        )
    return query_gap(
        kind, None, clear_when=condition, retry_safe=False, next_action=action
    )


def diagnostic_result(ctx, result, message=""):
    from logbook_cli.document import LbError, parse_text
    from logbook_cli.services.capabilities import locate
    from logbook_cli.services.common import load

    value = (
        dict(result.value)
        if isinstance(result.value, dict)
        else {"result": result.value}
    )
    details = {"current": value.get("locator"), "preview": None}
    args = ctx.params
    task_id = value.get("task_id") or args.get("task_id") or ctx.meta.get("target_id")
    if result.code:
        error = value.get("error") or value.get("decision") or {}
        reason = error.get("code", "") if isinstance(error, dict) else str(error)
        details["refusal"] = refusal(message or reason, result.code)
    if args.get("log") and ctx.command_path.startswith("lb task "):
        try:
            doc = load(
                resolve_root(args.get("root")), args["log"], load_dependencies=False
            )
            if task_id:
                details["current"], gap = locate(doc, task_id)
                if result.preview_text is not None:
                    candidate = parse_text(
                        result.preview_text.encode(), doc.path, doc.root
                    )
                    candidate.markdown_authority = True
                    details["preview"], gap = locate(candidate, task_id, preview=True)
                elif args.get("dry_run") and details["current"]:
                    details["preview"] = dict(details["current"], kind="preview")
                if gap:
                    details["identity_gap"] = gap
            elif ctx.command.name == "list":
                rows = value.get("tasks", value.get("result", []))
                details["locators"] = [
                    dict(
                        task_id=r.get("id"),
                        path=r["path"],
                        line=r["line"],
                        kind="current",
                    )
                    for r in rows
                ]
            else:
                details["identity_gap"] = "missing_identity"
        except (LbError, OSError, ValueError):
            details["identity_gap"] = "unavailable"
    value["diagnostics"] = details
    value["locator"] = details["preview"] if args.get("dry_run") else details["current"]
    return Result(value, code=result.code)


def diagnostic_callback(callback):
    from functools import wraps

    from logbook_cli.document import EXIT_PATH, LbError
    from logbook_cli.services.common import Result

    @wraps(callback)
    def wrapped(**kwargs):
        if not kwargs.pop("diagnostics", False):
            return callback(**kwargs)
        if not kwargs.get("json"):
            raise click.UsageError("--diagnostics requires --json")
        ctx = click.get_current_context()
        ctx.meta["diagnostics"] = True
        if kwargs.get("task") and kwargs.get("stage"):
            from logbook_cli.commands.tasks import selected_id

            ctx.meta["target_id"] = selected_id(kwargs)
        try:
            return callback(**kwargs)
        except (LbError, OSError) as exc:
            code = exc.code if isinstance(exc, LbError) else EXIT_PATH
            result = diagnostic_result(
                ctx, Result({"error": "refused"}, code), exc
            )
            render(result, True)
            raise click.exceptions.Exit(code) from exc

    return wrapped


def run_query(service, root, log, json, **options):
    from logbook_cli.document import EXIT_REFUSED, LbError

    try:
        value = service(resolve_root(root), log, **options)
    except LbError as exc:
        result = query_error(exc)
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        result = query_error(LbError("read failed", EXIT_REFUSED))
    else:
        result = query_result(**value)
    finish(result, json)
