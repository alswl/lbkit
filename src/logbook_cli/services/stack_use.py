"""Confirm a single source edit under the catalog writer lock."""

import difflib
import hashlib
import json
import os

from logbook_cli.commands.common import query_error, query_gap, query_result
from logbook_cli.document import LbError, root_path
from logbook_cli.services import stack_build, stacks


def confirm(expected, preview):
    if expected != preview:
        raise stacks.conflict(stacks.CARDS, "Preview changed.")


def use(root, card, log_id, status, evidence, dry_run, expected):
    scope = dict(card_id=card, log_id=log_id)
    updated = []
    try:
        base = root_path(root)
        fd = os.open(base, stacks.DIR_FLAGS)
        try:
            snapshot = stacks.Snapshot(fd, base)
            with stack_build.writer(snapshot):
                return prepare(
                    snapshot, scope, status, evidence, dry_run, expected, updated
                )
        finally:
            os.close(fd)
    except (stacks.StackError, OSError, LbError) as exc:
        missing = (
            isinstance(exc, FileNotFoundError)
            or isinstance(exc, stacks.StackError)
            and exc.status == "missing"
        )
        return query_error(
            LbError("card unavailable", 3 if missing else 4),
            scope=scope,
            effects=dict(saved=bool(updated), sync_required=True if updated else None),
        )


def prepare(snapshot, scope, status, evidence, dry_run, expected, updated):
    sources = stacks.load(snapshot)
    path = f"{stacks.CARDS}/{scope['card_id']}.md"
    original = snapshot.contents.get(path)
    if original is None:
        raise stacks.StackError("missing", "CARD_MISSING", "Unknown card", path)
    logs = stacks.load_catalog(snapshot)
    if scope["log_id"] not in logs:
        raise stacks.invalid("REFERENCE_INVALID", "Unregistered log", stacks.CATALOG)
    content = stacks.edit_use(original, path, scope["log_id"], status, evidence)
    candidate = stacks.project_card(snapshot, logs, path, content)
    cards = [candidate if c["path"] == path else c for c in sources.cards]
    outputs = stack_build.render(stacks.Sources(cards, sources.readme))
    stale = stack_build.stale_outputs(snapshot, outputs)
    registry = stacks.yaml_mapping(snapshot.contents[stacks.CATALOG].decode(), stacks.CATALOG)
    registered = snapshot.paths[registry["logs"][scope["log_id"]]]
    manifest = [
        registered[:2],
        scope,
        status,
        evidence,
        snapshot.root_identity,
        {p: snapshot.paths[p] for p in ("stacks", stacks.CARDS, path, stacks.CATALOG)},
        hashlib.sha256(snapshot.contents[stacks.CATALOG]).hexdigest(),
        hashlib.sha256(original).hexdigest(),
        hashlib.sha256(content).hexdigest(),
    ]
    preview = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    changed = original != content
    diff = "".join(
        difflib.unified_diff(
            original.decode().splitlines(True),
            content.decode().splitlines(True),
            path,
            path,
            n=0,
        )
    )
    snapshot.recheck()
    if not dry_run:
        confirm(expected, preview)
        if changed:
            with snapshot.directory(stacks.CARDS) as fd:
                stack_build.publish(snapshot, fd, {path: content}, [path], updated)
    decision = "preview" if dry_run else "saved" if changed else "unchanged"
    return query_result(
        scope=scope,
        decision=decision,
        sources=[path, stacks.CATALOG],
        gaps=[query_gap("sync_required", stale, next_action="stack build")]
        if stale
        else [],
        changed=changed,
        saved=bool(updated),
        sync_required=bool(stale),
        preview=preview,
        diff=diff,
        text=f"{decision} {path} sync_required={bool(stale)}\n{diff}preview {preview}",
    )
