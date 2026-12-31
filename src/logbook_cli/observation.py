"""Observation state scope and read projection, separate from document state."""

import fcntl
import hashlib
import json
import os
import stat
import uuid
from contextlib import contextmanager
from copy import deepcopy

from logbook_cli import state
from logbook_cli.document import EXIT_PATH, EXIT_REFUSED, LbError
from logbook_cli.storage import legacy_document_lock


def scope(doc):
    from logbook_cli import unified

    if getattr(doc, "markdown_authority", False):
        path, _ = unified.locate(doc.root, doc.path, required=True)
        return path
    if unified.locate(doc.root, doc.path)[0] is not None:
        raise LbError("monitoring authority changed; reread context", EXIT_REFUSED)
    identity = doc.metadata.get("document", {}).get("identity", {}).get("uuid")
    name = identity or str(doc.path.relative_to(doc.root))
    path = state.directory(doc.path, doc.root) / "observations" / (name + ".json")
    if path.parent.is_symlink() or path.is_symlink():
        raise LbError(
            "invalid_transition: observation paths cannot be symlinks", EXIT_REFUSED
        )
    return path


def validate(value):
    from logbook_cli.services.agent_wait import validate as validate_targets
    from logbook_cli.wait_state import cursor_fields_valid

    if not isinstance(value, dict) or value.get("format") != "lb-observation":
        raise ValueError("unsupported observation format")
    if {"contexts", "target_revision"} & value.keys():
        raise ValueError("legacy observation fields require explicit migration")
    if type(value.get("revision")) is not int or value["revision"] < 0:
        raise ValueError("invalid observation revision")
    if (
        not isinstance(value.get("id"), str)
        or len(value["id"]) != 32
        or uuid.UUID(hex=value["id"]).hex != value["id"]
    ):
        raise ValueError("invalid observation identity")
    targets, _, _, _ = validate_targets(
        {"targets": value.get("targets")}, allow_empty=True
    )
    contexts = value.get("cursors")
    if not isinstance(contexts, list) or len(contexts) != len(targets):
        raise ValueError("invalid observation cursors")
    for cursor, target in zip(contexts, targets):
        if (
            not isinstance(cursor, dict)
            or not cursor_fields_valid(cursor, target)
            or cursor.get("binding") != target["binding"]
        ):
            raise ValueError("invalid observation cursor binding")
    if not isinstance(value.get("events"), list) or not isinstance(
        value.get("answers"), list
    ):
        raise ValueError("invalid event/answer collections")
    if "inbox" in value:
        from logbook_cli.services.async_monitoring import validate_record

        validate_record(value["inbox"])
        holder = value["inbox"]
        if "watch_policy" in holder and holder["revision"] == value["revision"]:
            from logbook_cli.adapters import watch

            watch.collectors(holder, targets)


def decode_for_migration(data):
    """Normalize the historical standalone field pair before canonical validation."""
    if len(data) > STATE_LIMIT:
        raise ValueError("oversized observation")
    value = state.decode_json(data)
    if isinstance(value, dict):
        aliases = {"contexts": "cursors", "target_revision": "revision"}
        legacy = aliases.keys() & value.keys()
        if legacy:
            if any(field in value for field in aliases.values()):
                raise ValueError(
                    "ambiguous observation schema: legacy and current fields coexist"
                )
            if legacy != aliases.keys():
                raise ValueError("incomplete legacy observation field pair")
            for old, current in aliases.items():
                value[current] = value.pop(old)
    validate(value)
    return value


@contextmanager
def parent_directory(path, root, create=False):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parent.relative_to(root).parts:
            try:
                child = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                )
            except FileNotFoundError:
                if not create:
                    yield None
                    return
                os.mkdir(part, 0o700, dir_fd=fd)
                os.fsync(fd)
                child = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                )
            except OSError as exc:
                raise LbError(
                    "invalid_transition: unsafe observation directory", EXIT_REFUSED
                ) from exc
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def read_bytes(doc):
    if getattr(doc, "markdown_authority", False):
        from logbook_cli import unified

        _, value = unified.locate(doc.root, doc.path, required=True)
        return None if value["monitoring"] is None else encode(value["monitoring"])
    path = scope(doc)
    with parent_directory(path, doc.root) as directory:
        if directory is None:
            return None
        try:
            fd = os.open(
                path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
            )
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise LbError(
                "invalid_transition: unsafe observation file", EXIT_REFUSED
            ) from exc
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise LbError(
                    "invalid_transition: observation must be regular", EXIT_REFUSED
                )
            return handle.read(8 * 1024 * 1024 + 1)


def _snapshot(doc):
    path = scope(doc)
    data = read_bytes(doc)
    try:
        if data is not None and len(data) > 8 * 1024 * 1024:
            raise ValueError("oversized observation")
        value = (
            json.loads(data, object_pairs_hook=state.unique_object)
            if data is not None
            else None
        )
        if data is not None:
            validate(value)
    except (ValueError, TypeError) as exc:
        raise LbError("invalid_transition: " + str(exc), EXIT_REFUSED) from exc
    return value, version_token(path, data), data


def version_token(path, data):
    framed = b"lb-observation\0" + str(path).encode() + b"\0"
    framed += b"absent" if data is None else b"present:" + data
    return hashlib.sha256(framed).hexdigest()


def read(doc):
    value, token, _ = _snapshot(doc)
    return value, token


def _terminal_binding(target, cursor, events):
    binding = target["binding"]
    baseline = target.get("baseline", {})
    if (
        baseline.get("state") == "exited"
        or cursor["state"] == "exited"
        or cursor["reported"] in {"identity_changed", "exited"}
    ):
        return True
    return any(
        isinstance(row, dict)
        and isinstance(row.get("observation"), dict)
        and row["observation"].get("binding") == binding
        and row["observation"].get("kind") in {"identity_changed", "exited"}
        for row in events
    )


def writer(doc):
    project = (
        doc.root if getattr(doc, "markdown_authority", False)
        else state.project(doc.path, doc.root)
    )
    return legacy_document_lock(
        doc.root, project, busy="writer_busy: another state writer is active"
    )


def configure(doc, targets, contexts, expected, dry_run):
    from contextlib import ExitStack

    with listener_lock(doc), ExitStack() as actions:
        current, observed_token = read(doc)
        if expected != observed_token:
            raise LbError("version_conflict: reread observation context", EXIT_REFUSED)
        affected = (
            []
            if current is None
            else [
                item["binding"]
                for item in current["targets"]
                if item["binding"] not in [row["binding"] for row in targets]
            ]
        )
        if not dry_run:
            for binding in sorted(affected, key=encode):
                actions.enter_context(action_lock(doc, binding))
        with writer(doc):
            return _configure(doc, targets, contexts, expected, dry_run)


def _configure(doc, targets, contexts, expected, dry_run):
    if not doc.metadata.get("document", {}).get("identity", {}).get("uuid"):
        raise LbError("identity_missing: migrate the document explicitly", EXIT_REFUSED)
    value, current, before = _snapshot(doc)
    if expected != current:
        raise LbError("version_conflict: reread observation context", EXIT_REFUSED)
    if value and value.get("inbox", {}).get("state", "stopped") != "stopped":
        raise LbError("stop the asynchronous inbox before configuring targets", EXIT_REFUSED)
    path = scope(doc)
    value = value or {
        "format": "lb-observation",
        "id": uuid.uuid4().hex,
        "events": [],
        "answers": [],
    }
    normalize_source_positions(value)
    bindings = [item["binding"] for item in targets]
    for answer in value["answers"]:
        if (
            answer["status"] in {"unknown", "submitted"}
            and answer.get("binding") not in bindings
        ):
            raise LbError(
                "delivery_unresolved: cannot retire binding with pending Answer",
                EXIT_REFUSED,
            )
    import copy

    known = copy.deepcopy(value.get("retired", {}))
    active = {}
    for item, cursor in zip(value.get("targets", []), value.get("cursors", [])):
        key = hashlib.sha256(encode(item["binding"])).hexdigest()
        known[key] = {"target": item, "context": cursor}
        active[key] = known[key]
    selected = {}
    for item, cursor in zip(targets, contexts):
        key = hashlib.sha256(encode(item["binding"])).hexdigest()
        if key in known:
            if (
                "baseline" in item
                and item["baseline"] != known[key]["target"].get("baseline", {})
            ):
                raise LbError(
                    "invalid_transition: known binding baseline cannot reset",
                    EXIT_REFUSED,
                )
            context = known[key]["context"]
            if key not in active and _terminal_binding(
                known[key]["target"], context, value["events"]
            ):
                raise LbError(
                    "invalid_transition: terminal binding requires a new identity",
                    EXIT_REFUSED,
                )
            selected[key] = known[key]
        else:
            selected[key] = {"target": item, "context": cursor}
    if "targets" not in value or set(selected) != set(active):
        value.update(
            targets=[row["target"] for row in selected.values()],
            cursors=[row["context"] for row in selected.values()],
            retired={key: row for key, row in known.items() if key not in selected},
            revision=value.get("revision", 0) + 1,
        )
    admit(value)
    data = encode(value)
    if not dry_run and data != before:
        _publish(doc, data, before, create=True)
    return {
        "observation": value,
        "version_token": current if dry_run else version_token(path, data),
        "dry_run": dry_run,
    }


STATE_LIMIT = 8 * 1024 * 1024
EVENT_LIMIT = 4096
ANSWER_LIMIT = 4096
HISTORY_LIMIT = 8192
RECORD_LIMIT = 16 * 1024
LIFECYCLE_RESERVE = 64 * 1024


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n").encode()


def compact_gap_reconciled(value):
    from logbook_cli import unified

    compact = value.get("saturated_exit", {})
    reconciliation = value.get("saturated_exit_reconciliation", {})
    return bool(compact.get("gap")) and (
        reconciliation.get("generation") == compact.get("generation")
        and reconciliation.get("exit_sha256") == unified.digest(compact)
    )


def compact_gap_pending(value):
    return bool(
        value.get("saturated_exit", {}).get("gap")
    ) and not compact_gap_reconciled(value)


def admit(value, *, new_work=True, terminal=False):
    """Account for actual bytes and every outstanding completion before a write.

    Reservations are derived from protected durable state, never a caller quota.
    A terminal operation may consume its own reservation without reserving a new
    observation batch. Unresolved objects always retain their completion budget.
    """
    events, answers = value["events"], value["answers"]
    batch = len(value["targets"]) if new_work else 0
    lifecycle = lifecycle_slots(value)
    pending = sum(event.get("handling") != "resolved" for event in events)
    steps = sum(
        {"unknown": 2, "submitted": 1, "confirmed": 0, "not_submitted": 0}.get(
            answer.get("status"), 2
        )
        for answer in answers
    )
    history = sum(len(row.get("history", [])) for row in [*events, *answers])
    reserved_history = pending + steps + batch + lifecycle
    # One batch event plus its conclusion/history; one conclusion and one history
    # record per pending Event; receipt plus history per remaining Answer step.
    reserved_bytes = LIFECYCLE_RESERVE + RECORD_LIMIT * (
        3 * (batch + lifecycle) + 2 * pending + 2 * steps
    )
    exhausted = (
        len(events) + batch + lifecycle > EVENT_LIMIT
        or len(answers) > ANSWER_LIMIT
        or history + reserved_history > HISTORY_LIMIT
        or len(encode(value)) + reserved_bytes > STATE_LIMIT
    )
    holder = value.get("inbox", {})
    compact_exit = (
        terminal
        and not new_work
        and holder.get("state") == "stopped"
        and (
            value.get("saturated_exit", {}).get("generation") == holder.get("generation")
            or compact_gap_reconciled(value)
        )
        and len(events) <= EVENT_LIMIT
        and len(answers) <= ANSWER_LIMIT
        and history <= HISTORY_LIMIT
        and len(encode(value)) <= STATE_LIMIT
    )
    if exhausted and not compact_exit:
        raise LbError(
            "capacity_exceeded: completion space must remain available", EXIT_REFUSED
        )
    for row in [*events, *answers]:
        _evidence_bounds(row)
        for entry in row.get("history", []):
            if len(encode(entry)) > RECORD_LIMIT:
                raise LbError(
                    "capacity_exceeded: transition record exceeds 16 KiB", EXIT_REFUSED
                )
        for field in ("conclusion", "receipt", "confirmation"):
            if field in row and len(encode(row[field])) > RECORD_LIMIT:
                raise LbError(
                    "capacity_exceeded: completion record exceeds 16 KiB", EXIT_REFUSED
                )


def lifecycle_slots(value):
    holder = value.get("inbox", {})
    if holder.get("state") not in {"starting", "ready", "stopping", "failed"}:
        return 0
    from logbook_cli import unified

    keys = {f"herdr-gap:{holder['generation']}"}
    if holder.get("deadline_at") is not None:
        keys.add(f"deadline:{holder['epoch']}")
    observed = {
        (fact["event_id"], unified.digest(fact["binding"]))
        for row in value["events"]
        if (fact := row["observation"]).get("event_id") in keys
    }
    return sum(
        (key, unified.digest(target["binding"])) not in observed
        for key in keys
        for target in value["targets"]
    )


def _evidence_bounds(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if (
                key in {"summary", "reason"}
                and isinstance(item, str)
                and len(item.encode()) > 4096
            ):
                raise LbError("capacity_exceeded: summary exceeds 4 KiB", EXIT_REFUSED)
            if key in {"evidence", "references"} and isinstance(item, list):
                if len(item) > 4 or any(
                    isinstance(ref, str) and len(ref.encode()) > 2048 for ref in item
                ):
                    raise LbError(
                        "capacity_exceeded: at most four 2 KiB references", EXIT_REFUSED
                    )
            _evidence_bounds(item)
    elif isinstance(value, list):
        for item in value:
            _evidence_bounds(item)


def _publish(doc, data, before, *, create=False, guard=None):
    from logbook_cli.services.workflow_pairs import guard_structural_write

    guard_structural_write(doc.root, doc.path)
    if getattr(doc, "markdown_authority", False):
        from logbook_cli import unified

        with unified.writer(doc.root, doc.path):
            target, value = unified.locate(doc.root, doc.path, required=True)
            if guard is not None:
                guard(value)
            current = (
                None if value["monitoring"] is None else encode(value["monitoring"])
            )
            if current != before:
                raise LbError("version_conflict: monitoring changed", EXIT_REFUSED)
            value["monitoring"] = json.loads(
                data, object_pairs_hook=state.unique_object
            )
            unified.publish_run(doc.root, target, value, requires_dependencies=False)
        return
    from logbook_cli.storage import replace_bytes_at

    path = scope(doc)
    try:
        with parent_directory(path, doc.root, create=create) as directory:
            replace_bytes_at(directory, path.name, data, before)
    except OSError as exc:
        raise LbError(
            "persistence_failed: reread actual Observation state before recovery",
            EXIT_PATH,
        ) from exc


def _lock_file(directory, name, *, create):
    if directory is None:
        raise LbError(
            "invalid_transition: coordination directory disappeared", EXIT_REFUSED
        )
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    if create:
        try:
            return os.open(
                name, flags | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory
            )
        except FileExistsError:
            pass
    return os.open(name, flags, dir_fd=directory)


@contextmanager
def listener_lock(doc, *, create=False):
    path = scope(doc).with_suffix(".listener")
    with parent_directory(path, doc.root) as directory:
        if directory is None:
            yield
            return
        try:
            fd = _lock_file(directory, path.name, create=create)
        except FileNotFoundError:
            yield
            return
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise LbError("listener_busy: unsafe listener lock", EXIT_REFUSED)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise LbError(
                    "listener_busy: observation already has a listener", EXIT_REFUSED
                ) from exc
            yield fd
        finally:
            os.close(fd)


def source_position(value, binding):
    from logbook_cli import unified

    return value.get("source_positions", {}).get(unified.digest(binding), {})


def save_source_position(value, binding, **position):
    from logbook_cli import unified

    value.setdefault("source_positions", {}).setdefault(unified.digest(binding), {}).update(position)


def stored_cursors(value):
    yield from value.get("cursors", ())
    for row in value.get("retired", {}).values():
        yield row["context"]


def normalize_source_positions(value):
    for cursor in stored_cursors(value):
        sources = {}
        for field in ("native_position", "native_completion"):
            if field in cursor:
                sources[field] = cursor.pop(field)
        if sources:
            current = source_position(value, cursor["binding"])
            save_source_position(value, cursor["binding"], **(sources | current))


def change_with_run(doc, mutate):
    """Reduce against observation and execution from the same authoritative image."""
    from logbook_cli import unified

    with writer(doc), unified.writer(doc.root, doc.path):
        path, run = unified.locate(doc.root, doc.path, required=True)
        value = run["monitoring"]
        if value is None:
            raise LbError("observation_not_configured", EXIT_REFUSED)
        before = encode(value)
        normalize_source_positions(value)
        mutate(value, run)
        if encode(value) != before:
            admit(value, new_work=False)
            unified.publish_run(doc.root, path, run, requires_dependencies=False)


def _change(doc, expected, mutate, *, new_work=False, dry_run=False, guard=None, terminal=False):
    """Apply an owned delta to fresh protected state; never save a stale snapshot."""
    with writer(doc):
        value, token, before = _snapshot(doc)
        if value is None:
            raise LbError(
                "observation_not_configured: configure before wait", EXIT_REFUSED
            )
        if expected is not None and token != expected:
            raise LbError("version_conflict: reread observation context", EXIT_REFUSED)
        canonical_before = encode(value)
        normalize_source_positions(value)
        mutate(value)
        data = encode(value)
        if data == canonical_before:
            return value, token
        admit(value, new_work=new_work, terminal=terminal)
        if not dry_run and data != before:
            _publish(doc, data, before, guard=guard)
        return value, token if dry_run else version_token(scope(doc), data)


def mark_possible_native_overlap(value, rows):
    """Keep ambiguous cross-source evidence separate and hold automatic delivery."""
    for row in rows:
        fact = row["observation"]
        if fact.get("kind") != "settled" or not fact.get("operation_id"):
            continue
        for other in value["events"]:
            evidence = other["observation"]
            if (
                other is row or evidence.get("kind") != "settled"
                or evidence.get("operation_id") != fact["operation_id"]
                or evidence.get("binding") != fact.get("binding")
            ):
                continue
            if fact.get("source") == "bound_receipt" and evidence.get("native_completion"):
                receipt, observed = row, other
            elif evidence.get("source") == "bound_receipt" and fact.get("native_completion"):
                receipt, observed = other, row
            else:
                continue
            peers = receipt.setdefault("possible_native_overlap", [])
            if observed["id"] not in peers:
                peers.append(observed["id"])


def record_sample(value, index, cursor, events):
    """Merge a sample inside the listener's existing protected state transaction."""
    current = value["cursors"][index]
    binding = value["targets"][index]["binding"]
    if cursor["binding"] != binding or any(e["binding"] != binding for e in events):
        raise LbError("invalid_transition: sample binding changed", EXIT_REFUSED)
    if cursor["sequence"] < current["sequence"]:
        raise LbError("invalid_transition: sample cursor moved backwards", EXIT_REFUSED)

    cursor = deepcopy(cursor)
    # Durable event evidence owns the question revision. Older readers expect
    # the persisted cursor without this transient observation field.
    cursor.pop("question_identity", None)
    value["cursors"][index] = cursor
    existing = {event["id"] for event in value["events"]}
    canonical_binding = json.dumps(binding, separators=(",", ":"), sort_keys=True)
    key_prefix = value["id"] + ":" + hashlib.sha256(canonical_binding.encode()).hexdigest()
    added = []
    for event in events:
        key = key_prefix + ":" + event["event_id"]
        if key not in existing:
            saved = {
                "id": key,
                "observation": deepcopy(event),
                "handling": "pending",
                "history": [],
            }
            value["events"].append(saved)
            existing.add(key)
            added.append(saved)
    mark_possible_native_overlap(value, added)
    return added


@contextmanager
def action_lock(doc, binding):
    digest = hashlib.sha256(encode(binding)).hexdigest()
    path = scope(doc).with_suffix(".action-" + digest)
    with parent_directory(path, doc.root) as directory:
        fd = _lock_file(directory, path.name, create=True)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise LbError("invalid_transition: unsafe action lock", EXIT_REFUSED)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise LbError(
                    "delivery_unresolved: binding action is active", EXIT_REFUSED
                ) from exc
            yield
        finally:
            os.close(fd)


def event_transition(value, event_id, action_id, action, payload):
    import copy
    from datetime import datetime, timezone

    event = next((row for row in value["events"] if row["id"] == event_id), None)
    if event is None:
        raise LbError("invalid_transition: unknown Event", EXIT_REFUSED)
    digest = hashlib.sha256(encode({"action": action, "payload": payload})).hexdigest()
    previous = next((row for row in event["history"] if row["id"] == action_id), None)
    if previous is not None:
        if previous["digest"] != digest:
            raise LbError(
                "invalid_transition: action ID content conflict", EXIT_REFUSED
            )
        return copy.deepcopy(previous["result"])
    if event["handling"] == "resolved":
        raise LbError("invalid_transition: Event is already resolved", EXIT_REFUSED)
    if action == "resolve":
        if event["observation"]["kind"] == "needs_input" and "obsolete" not in payload:
            raise LbError(
                "invalid_transition: answering requires matched Answer confirmation",
                EXIT_REFUSED,
            )
        binding = event["observation"]["binding"]
        if any(
            answer.get("status") in {"unknown", "submitted"}
            and (answer.get("event_id") == event_id or answer.get("binding") == binding)
            for answer in value["answers"]
        ):
            raise LbError(
                "delivery_unresolved: reconcile pending Answer first", EXIT_REFUSED
            )
    conclusion = {
        "action": action,
        "payload": copy.deepcopy(payload),
        "source": "caller",
    }
    result = {
        "event_id": event_id,
        "handling": "deferred" if action == "defer" else "resolved",
        "conclusion": conclusion,
    }
    event.update(handling=result["handling"], conclusion=conclusion)
    event["history"].append(
        {
            "id": action_id,
            "digest": digest,
            "action": action,
            "at": datetime.now(timezone.utc).isoformat(),
            "result": copy.deepcopy(result),
        }
    )
    return result


def _require_matching_answer_question(event, correlation):
    question = event["observation"].get("question")
    native_id = question.get("id") if isinstance(question, dict) else None
    answer_id = correlation.get("question_id")
    if native_id is not None and answer_id is not None and native_id != answer_id:
        raise LbError(
            "identity_changed: saved Event names a different native question",
            EXIT_REFUSED,
        )


def answer_intent(
    value, event_id, operation_id, mode, request_digest, correlation, *, create
):
    import copy

    previous = next(
        (row for row in value["answers"] if row["id"] == operation_id), None
    )
    event = next((row for row in value["events"] if row["id"] == event_id), None)
    if event is None:
        raise LbError("invalid_transition: unknown Event", EXIT_REFUSED)
    if previous is not None:
        if (
            previous["request_digest"] != request_digest
            or previous["mode"] != mode
            or previous["event_id"] != event_id
        ):
            raise LbError(
                "invalid_transition: operation ID content/mode conflict", EXIT_REFUSED
            )
        _require_matching_answer_question(event, previous)
        return copy.deepcopy(previous)
    if event["handling"] == "resolved" or event["observation"]["kind"] != "needs_input":
        raise LbError(
            "invalid_transition: Answer requires an unresolved question", EXIT_REFUSED
        )
    _require_matching_answer_question(event, correlation)
    binding = event["observation"]["binding"]
    if any(
        row.get("binding") == binding and row["status"] in {"unknown", "submitted"}
        for row in value["answers"]
    ):
        raise LbError(
            "delivery_unresolved: reconcile existing attempt before retry", EXIT_REFUSED
        )
    if not create:
        return None
    answer = {
        "id": operation_id,
        "mode": mode,
        "event_id": event_id,
        "binding": copy.deepcopy(binding),
        "status": "unknown",
        "request_digest": request_digest,
        "history": [],
        **correlation,
    }
    value["answers"].append(answer)
    return copy.deepcopy(answer)


def answer_receipt(value, operation_id, receipt, source):
    import copy

    answer = next(row for row in value["answers"] if row["id"] == operation_id)
    allowed = {
        "receipt_id",
        "outcome",
        "question_id",
        "answer_digest",
        "evidence",
        "non_submission",
        "executor_terminated",
    }
    if (
        not isinstance(receipt, dict)
        or set(receipt) - allowed
        or not {"receipt_id", "outcome", "answer_digest", "evidence"}.issubset(receipt)
        or not isinstance(receipt["receipt_id"], str)
        or not 1 <= len(receipt["receipt_id"]) <= 512
        or receipt["outcome"] not in {"submitted", "confirmed", "not_submitted"}
        or receipt["answer_digest"] != answer["answer_digest"]
        or receipt.get("question_id") != answer.get("question_id")
        or not isinstance(receipt["evidence"], list)
        or not receipt["evidence"]
        or any(
            not isinstance(ref, str) or not ref.strip() for ref in receipt["evidence"]
        )
    ):
        raise LbError(
            "invalid_transition: receipt does not match question/answer", EXIT_REFUSED
        )
    _evidence_bounds(receipt)
    if len(encode(receipt)) > RECORD_LIMIT:
        raise LbError("capacity_exceeded: receipt exceeds 16 KiB", EXIT_REFUSED)
    if receipt["outcome"] == "confirmed":
        event = next(row for row in value["events"] if row["id"] == answer["event_id"])
        _require_matching_answer_question(event, answer)
    digest = hashlib.sha256(encode({"receipt": receipt, "source": source})).hexdigest()
    previous = next(
        (row for row in answer["history"] if row["id"] == receipt["receipt_id"]), None
    )
    if previous is not None:
        if previous["digest"] != digest:
            raise LbError("invalid_transition: contradictory receipt", EXIT_REFUSED)
        return copy.deepcopy(answer)
    outcome = receipt["outcome"]
    if answer["status"] in {"confirmed", "not_submitted"}:
        raise LbError("invalid_transition: terminal Answer cannot change", EXIT_REFUSED)
    if outcome == "not_submitted" and (
        not isinstance(receipt.get("non_submission"), str)
        or not receipt["non_submission"].strip()
        or (
            answer["mode"] == "external"
            and receipt.get("executor_terminated") is not True
        )
    ):
        raise LbError(
            "delivery_unresolved: affirmative non-submission and executor termination required",
            EXIT_REFUSED,
        )
    answer["status"] = outcome
    answer["history"].append(
        {
            "id": receipt["receipt_id"],
            "digest": digest,
            "receipt": copy.deepcopy(receipt),
            "source": source,
        }
    )
    if outcome == "confirmed":
        event = next(row for row in value["events"] if row["id"] == answer["event_id"])
        event["handling"] = "resolved"
        event["conclusion"] = {
            "source": source,
            "answer_id": operation_id,
            "receipt_id": receipt["receipt_id"],
            "evidence": receipt["evidence"],
        }
    return copy.deepcopy(answer)
