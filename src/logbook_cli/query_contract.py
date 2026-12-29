"""Query envelopes and layout-specific write requirements."""


def query_scope(doc, *, task_id=None, route_ref=None):
    identity = doc.metadata.get("document", {}).get("identity", {})
    return {
        "log_path": doc.path.relative_to(doc.root).as_posix(),
        "run_id": identity.get("uuid") if doc.markdown_authority else None,
        "route_ref": route_ref,
        "task_id": task_id,
    }


class QueryFailure(Exception):
    """A semantic query failure with only safe response metadata."""

    def __init__(self, reason, *, scope=None, effects=None):
        super().__init__(reason)
        self.reason = reason
        self.scope = scope
        self.effects = effects


def supports_layout(doc, *, unified):
    """Check the declared operation layout. None allows either layout."""
    return unified is None or unified == doc.markdown_authority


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


def query_result(*, scope, decision, sources, gaps, **fields):
    """Assemble the structured query envelope in its public field order."""
    return {
        **fields,
        "scope": scope,
        "decision": decision,
        "sources": sources,
        "gaps": gaps,
    }


def query_failure_fields(reason, *, scope=None, effects=None):
    return {
        "scope": scope,
        "error": reason,
        "effects": effects,
        "gaps": [query_gap(reason, scope)],
    }
