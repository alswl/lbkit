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
