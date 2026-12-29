"""Query envelopes and layout-specific write requirements."""

from logbook_cli.services.common import Result, SnapshotChanged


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
            "context": (
                "agent monitoring context"
                if doc.markdown_authority
                else "agent observation context"
            ),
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
