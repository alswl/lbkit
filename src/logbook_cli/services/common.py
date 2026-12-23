"""Common read and write boundaries for logbook use cases."""

import difflib
from dataclasses import dataclass
from pathlib import Path

from logbook_cli.document import (
    EXIT_REFUSED,
    Document,
    LbError,
    parse,
    path_error,
    require_preflight_clear,
    require_token,
    root_path,
    safe_path,
)
from logbook_cli.edit import require_valid_candidate
from logbook_cli.storage import write_bytes


@dataclass
class Result:
    value: object
    code: int = 0
    text: str | None = None
    preview_text: str | None = None


def load(root: str, log: str, *, load_dependencies: bool = True) -> Document:
    base = root_path(root)
    from logbook_cli import unified
    from logbook_cli.repository import read_document

    path = safe_path(base, log, field="LOG")
    _, value = unified.locate(base, path)
    return (
        read_document(base, path, load_dependencies=load_dependencies)
        if value
        else parse(path, base)
    )


def recover(root: str, log: str, expected: str | None, dry_run: bool) -> Result:
    from logbook_cli import unified
    from logbook_cli.services import dependency_transaction
    from logbook_cli.storage import recover as recover_state

    base = root_path(root)
    path = base / Path(log)
    try:
        resolved = path.resolve()
        symlink = path.is_symlink()
    except (OSError, RuntimeError, ValueError) as exc:
        raise path_error("LOG", log, base, f"path cannot be resolved: {exc}") from exc
    if symlink or not resolved.is_relative_to(base):
        raise path_error("LOG", log, base, "recovery requires a non-symlink path inside the root")
    path = resolved
    run, _ = unified.locate(base, path, recovering_dependencies=True)
    if run is not None and dependency_transaction.present(run):
        return Result(dependency_transaction.recover(base, path, expected, dry_run))
    return Result(recover_state(base, path, expected, dry_run))


def writable(root: str, log: str, token: str) -> Document:
    doc = load(root, log)
    if not doc.markdown_authority:
        require_token(doc, token)
    require_preflight_clear(doc)
    from logbook_cli.document import EXIT_REFUSED, LbError
    from logbook_cli.lifecycle import get

    if get(doc)["value"] in {"paused", "completed", "terminated"}:
        raise LbError(
            "lifecycle stops ordinary writes; reconcile/reopen via state-set",
            EXIT_REFUSED,
        )
    return doc


def save(doc: Document, changed: str, dry_run: bool, *, dependency_graph=None, **details: object) -> Result:
    from logbook_cli.state import encode, path_for, section, token

    if doc.markdown_authority:
        from logbook_cli.repository import edit_document

        for key, archived in doc.metadata.get("task-archive", {}).items():
            if "content" in archived:
                nl = "\r\n" if b"\r\n" in doc.data else "\n"
                fence = "`" * max(
                    3,
                    max(
                        (
                            len(m[0]) + 1
                            for m in __import__("re").finditer(
                                r"`{3,}", archived["content"]
                            )
                        ),
                        default=3,
                    ),
                )
                changed += (
                    nl
                    + "### Archived Task "
                    + key
                    + nl
                    + nl
                    + archived.get("basis", "")
                    + nl
                    + fence
                    + "markdown"
                    + nl
                    + archived["content"].rstrip()
                    + nl
                    + fence
                    + nl
                )
        require_valid_candidate(doc, changed)
        return Result({
            **edit_document(doc, changed, dry_run, dependency_graph=dependency_graph),
            **details,
        }, preview_text=changed if dry_run else None)
    require_valid_candidate(doc, changed)
    write_bytes(doc, changed.encode("utf-8"), dry_run)
    path = str(doc.path.relative_to(doc.root))
    value = {
        "path": path,
        "dry_run": dry_run,
        "issues_introduced": [],
        "version_token": doc.token
        if dry_run
        else token(changed.encode("utf-8"), encode(doc.metadata)),
        **details,
    }
    diff = None
    if dry_run:
        diff = "".join(
            difflib.unified_diff(
                doc.text.splitlines(keepends=True),
                changed.splitlines(keepends=True),
                fromfile=path,
                tofile=path,
            )
        )
        state_label = "{}#{}".format(
            path_for(doc.path, doc.root).relative_to(doc.root),
            section(doc.path, doc.root),
        )
        state_diff = "".join(
            difflib.unified_diff(
                (doc.state_data or b"").decode().splitlines(keepends=True),
                (encode(doc.metadata) or b"").decode().splitlines(keepends=True),
                fromfile=state_label,
                tofile=state_label,
            )
        )
        diff += state_diff
        value["diff"] = diff
    return Result(value, text=diff, preview_text=changed if dry_run else None)


def query_step(
    operation, *, required_context, source=None, satisfied=None, blocked_by=()
):
    """Missing proof cannot become success. Explicit blockers take precedence."""
    state = "unknown"
    if blocked_by:
        state = "blocked"
    elif source and satisfied is not None:
        state = "satisfied" if satisfied else "pending"
    return {
        "operation": operation,
        "state": state,
        "source": source,
        "required_context": required_context,
        "blocked_by": list(blocked_by),
    }


@dataclass
class QuerySnapshot:
    """Private inputs for one query. Never serialize the raw records."""

    doc: Document
    execution: dict | None = None
    execution_version: str | None = None
    monitoring: dict | None = None
    monitoring_version: str | None = None
    run: dict | None = None

    def execution_rows(self, rows):
        from logbook_cli.services import run_ownership, task_execution_view

        if self.execution_version is None:
            raise ValueError("execution was not requested")
        records = self.execution or {}
        unified_run = self.doc.markdown_authority
        coordinator = run_ownership.view(records) if unified_run else None
        observed = task_execution_view.confirmations(records) if unified_run else {}
        return [
            {
                "run_coordinator": coordinator,
                **task_execution_view.execution_row(
                    row,
                    records,
                    observed,
                    unverified=not unified_run
                    or self.doc.sync_status != "synced"
                    or not row["id"],
                ),
            }
            for row in rows
        ]

    def delivery_step(self, task_id: str, operation_id: str) -> dict:
        """Only the original send to the current binding proves submission."""
        from logbook_cli import unified
        from logbook_cli.task_identity import bindings

        step = query_step("send", required_context="execution")
        if not self.doc.markdown_authority or not self.execution:
            return step
        try:
            if task_id not in bindings(self.doc):
                return step
        except LbError:
            return step
        op = self.execution["operations"].get(operation_id)
        runtime = self.execution["tasks"].get(task_id, {})
        key = runtime.get("current_binding_id")
        binding = runtime.get("execution_bindings", {}).get(key)
        if (
            not op
            or not binding
            or op["id"] != operation_id
            or op.get("provenance") != "adapter"
            or binding["id"] != key
        ):
            return step
        request = op["request"]
        expected = {
            "run_id": self.doc.metadata["document"]["identity"]["uuid"],
            "task_id": task_id,
            "binding_id": key,
            "session_id": binding["session_id"],
            "binding_digest": unified.digest(binding),
            "recipient": binding["subject"]["subject_id"],
        }
        if request.get("action") == "self-check" or any(
            request.get(k) != v for k, v in expected.items()
        ):
            return step
        source = {
            "run_id": expected["run_id"],
            "task_id": task_id,
            "binding_id": key,
            "operation_id": operation_id,
        }
        if op["outcome"] == "unknown":
            return query_step(
                "send",
                required_context="execution",
                source=source,
                blocked_by=["unknown_delivery"],
            )
        if self.doc.sync_status == "synced" and op["outcome"] in {
            "submitted",
            "not_submitted",
        }:
            return query_step(
                "send",
                required_context="execution",
                source=source,
                satisfied=op["outcome"] == "submitted",
            )
        return step


class SnapshotChanged(LbError):
    def __init__(self):
        super().__init__("inconsistent snapshot; reread context", EXIT_REFUSED)


def query_snapshot(
    root: str,
    log: str,
    *,
    with_execution=False,
    with_monitoring=False,
    load_dependencies=False,
) -> QuerySnapshot:
    """Collect only requested local evidence and reject mixed revisions."""
    import hashlib

    from logbook_cli import execution, observation, state, unified
    from logbook_cli.repository import read_document

    base = root_path(root)
    path = safe_path(base, log, field="LOG")
    target, run = unified.locate(base, path)
    if run and run["identity"]["log_path"] != state.section(path, base):
        raise LbError("expected the primary Logbook", EXIT_REFUSED)
    doc = (
        read_document(base, path, load_dependencies=load_dependencies)
        if run
        else parse(path, base)
    )
    if doc.unified_state_path != target or doc.markdown_authority != bool(run):
        raise SnapshotChanged()
    if run and doc.metadata["document"]["identity"]["uuid"] != run["identity"]["run_id"]:
        raise SnapshotChanged()
    snapshot = QuerySnapshot(doc, run=run)
    if with_execution:
        if run:
            snapshot.execution = run["execution"]
            snapshot.execution_version = unified.section_token(run, "execution")
        else:
            legacy_path, data, snapshot.execution = execution.read(doc)
            snapshot.execution_version = hashlib.sha256(data).hexdigest()
    if with_monitoring:
        snapshot.monitoring, snapshot.monitoring_version = observation.read(doc)
    if not run:
        if with_execution and execution.read(doc)[:2] != (legacy_path, data):
            raise SnapshotChanged()
        if state.load(path, base)[0] != doc.state_data:
            raise SnapshotChanged()
    if with_monitoring and observation.read(doc)[1] != snapshot.monitoring_version:
        raise SnapshotChanged()
    if (
        unified.locate(base, path) != (target, run)
        or state.read_regular(base, path) != doc.data
    ):
        raise SnapshotChanged()
    return snapshot


def query_route(snapshot):
    """Read route and confirmation inputs without invoking runtime adapters."""
    from logbook_cli.services.route_evidence import read_bound_evidence
    from logbook_cli.services.route_scope import route_scope

    try:
        route = route_scope(snapshot.doc)
    except (LbError, ValueError):
        return {}, None
    if snapshot.run:
        try:
            return route, read_bound_evidence(snapshot.doc, snapshot.run["identity"])
        except (LbError, OSError, ValueError):
            pass
    return route, None


def verify_query(snapshot, route_inputs):
    """Reject changes during route evaluation or bounded live reads."""
    doc = snapshot.doc
    current = query_snapshot(
        str(doc.root), str(doc.path), with_execution=True,
        with_monitoring=snapshot.monitoring_version is not None, load_dependencies=True,
    )
    if (current.doc.token != doc.token or current.run != snapshot.run
            or current.execution_version != snapshot.execution_version
            or current.monitoring_version != snapshot.monitoring_version
            or query_route(current) != route_inputs):
        raise SnapshotChanged()
