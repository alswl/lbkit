"""One-shot bounded Herdr observation; no durable state or business mutations."""

import asyncio
import base64
import json
import math
import signal
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone

from logbook_cli import wait_state
from logbook_cli.adapters import claude_questions, herdr
from logbook_cli.document import EXIT_USAGE, LbError, root_path, safe_path
from logbook_cli.services.common import Result
from logbook_cli.storage import WriterBusy

LIMIT = 1024 * 1024
KEYS = {
    "machine",
    "server",
    "workspace_id",
    "tab_id",
    "pane_id",
    "agent_id",
    "session_id",
}
EVENT_KINDS = {
    "needs_input",
    "settled",
    "exited",
    "identity_changed",
    "observation_gap",
    "unavailable",
}


def unresolved_events(value, targets):
    """Carry caller-owned work separately from notification deduplication."""
    if not isinstance(value, list) or len(value) > 256:
        raise ValueError("unresolved_events must contain at most 256 events")
    unique = {}
    for event in value:
        if (
            not isinstance(event, dict)
            or event.get("binding") not in [t["binding"] for t in targets]
            or not isinstance(event.get("event_id"), str)
            or not 1 <= len(event["event_id"]) <= 512
            or event.get("kind") not in EVENT_KINDS
        ):
            raise ValueError("invalid unresolved event")
        identity = event["event_id"]
        if identity in unique and unique[identity] != event:
            raise ValueError("conflicting unresolved event identity")
        unique[identity] = event
    return list(unique.values())


def encoded(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


def question_gap(indices):
    if not indices:
        return {}
    return {
        "capability_gap": wait_state.QUESTION_GAP,
        "capability_gap_targets": sorted(indices),
    }


def validate(value, *, allow_empty=False):
    if not isinstance(value, dict) or set(value) - {
        "targets",
        "after",
        "unresolved_events",
    }:
        raise ValueError(
            "request must contain targets, optional after and unresolved_events"
        )
    targets = value.get("targets")
    if (
        not isinstance(targets, list)
        or not (0 if allow_empty else 1) <= len(targets) <= 64
    ):
        raise ValueError("targets must contain 1..64 items")
    unique = {}
    for target in targets:
        if not isinstance(target, dict) or set(target) - {"binding", "baseline"}:
            raise ValueError("invalid target")
        binding = target.get("binding")
        if (
            not isinstance(binding, dict)
            or set(binding) != KEYS
            or any(
                not isinstance(v, str)
                or not v.strip()
                or len(v) > 512
                or "\n" in v
                or "\r" in v
                for v in binding.values()
            )
        ):
            raise ValueError("invalid binding")
        herdr.validate_session_binding(binding)
        baseline = target.get("baseline", {})
        if not isinstance(baseline, dict) or set(baseline) - {"state", "observed_at"}:
            raise ValueError("invalid baseline")
        if baseline and (
            baseline.get("state")
            not in {"working", "idle", "done", "blocked", "unknown", "exited"}
            or not isinstance(baseline.get("observed_at"), str)
        ):
            raise ValueError("invalid baseline observation")
        key = (binding["machine"], binding["server"], binding["pane_id"])
        if key in unique and unique[key] != target:
            raise ValueError("conflicting duplicate binding")
        unique[key] = target
    targets = list(unique.values())
    contexts = [wait_state.initial(t) for t in targets]
    pending = []
    if value.get("after") is not None:
        if not isinstance(value["after"], str):
            raise ValueError("invalid continuation")
        token = json.loads(base64.b64decode(value["after"], validate=True))
        if not isinstance(token, dict) or set(token) != {"contexts", "events"}:
            raise ValueError("invalid continuation fields")
        contexts, pending = token["contexts"], token["events"]
        if (
            not isinstance(contexts, list)
            or len(contexts) != len(targets)
            or not isinstance(pending, list)
            or len(pending) > 64
        ):
            raise ValueError("invalid continuation size")
        for c, t in zip(contexts, targets):
            if (
                not isinstance(c, dict)
                or not wait_state.cursor_fields_valid(c, t)
                or c["binding"] != t["binding"]
            ):
                raise ValueError("continuation identity differs")
            if (
                not isinstance(c["armed"], bool)
                or not isinstance(c["observed"], bool)
                or type(c["sequence"]) is not int
                or not 0 <= c["sequence"] < 2**53
            ):
                raise ValueError("invalid continuation state")
            if c["state"] not in {
                "working",
                "idle",
                "blocked",
                "unknown",
                "exited",
            } or c["reported"] not in {
                None,
                "needs_input",
                "settled",
                "exited",
                "identity_changed",
                "observation_gap",
                "unavailable",
            }:
                raise ValueError("invalid continuation observation")
        for event in pending:
            if (
                not isinstance(event, dict)
                or event.get("binding") not in [t["binding"] for t in targets]
                or event.get("kind")
                not in {
                    "needs_input",
                    "settled",
                    "exited",
                    "identity_changed",
                    "observation_gap",
                    "unavailable",
                }
            ):
                raise ValueError("invalid retained event")
    pending = unresolved_events(pending, targets)
    unresolved = unresolved_events(value.get("unresolved_events", []), targets)
    # Reserve room for all targets to produce an event in this call. Refuse before
    # observation rather than losing a return after its source has changed.
    if len(unresolved) + len(pending) + len(targets) > 256:
        raise ValueError("resolve retained events before continuing observation")
    if len(encoded([targets, contexts, pending, unresolved])) * 5 > LIMIT:
        raise ValueError("request cannot fit complete reusable result")
    return targets, contexts, pending, unresolved


class Interruption:
    def __init__(self):
        self.signum = 0
        self.requested = asyncio.Event()

    def interrupt(self, signum):
        self.signum = signum
        self.requested.set()


@contextmanager
def wait_signals():
    interruption = Interruption()
    loop = asyncio.get_running_loop()
    signums = (signal.SIGINT, signal.SIGTERM)
    previous = {signum: signal.getsignal(signum) for signum in signums}
    try:
        for signum in signums:
            loop.add_signal_handler(signum, interruption.interrupt, signum)
        yield interruption
    finally:
        for signum in signums:
            if loop.remove_signal_handler(signum) and previous[signum] is not None:
                signal.signal(signum, previous[signum])


async def observe_all(
    targets,
    contexts,
    pending,
    unresolved,
    timeout,
    on_sample=None,
    *,
    interruption=None,
    dispatch_for=None,
):
    with wait_signals() if interruption is None else nullcontext(interruption) as signs:
        return await observe_batch(
            targets, contexts, pending, unresolved, timeout, on_sample, signs,
            dispatch_for=dispatch_for,
        )


async def observe_batch(
    targets, contexts, pending, unresolved, timeout, on_sample, interruption,
    *, dispatch_for=None,
):
    deadline = time.monotonic() + timeout
    semaphore = asyncio.Semaphore(8)
    wake = asyncio.Event()
    stopping = False
    committing: set[asyncio.Task] = set()
    errors = set()
    gap_targets = set()
    scopes = {}

    async def call(machine, *args):
        async with asyncio.timeout(max(0, deadline - time.monotonic())):
            async with semaphore:
                return await herdr.invoke_bounded(
                    machine, *args, deadline=deadline, output_limit=256 * 1024
                )

    async def notify(index, events):
        if on_sample is None:
            return
        worker = asyncio.current_task()
        assert worker is not None
        committing.add(worker)
        try:
            await on_sample(index, contexts[index], events)
        except Exception:
            wake.set()
            raise
        finally:
            committing.remove(worker)

    async def worker(index, target):
        binding = target["binding"]
        if contexts[index]["reported"] in {"identity_changed", "exited"}:
            return
        try:
            # Remote profiles own their explicit session; status describes Local only.
            if binding["machine"] not in scopes:
                scopes[binding["machine"]] = asyncio.create_task(
                    call("local", *herdr.scope_command(binding["machine"]))
                )
            scope = await asyncio.shield(scopes[binding["machine"]])
            machine = herdr.scope_machine(
                binding["machine"], binding["server"], scope
            )
            while time.monotonic() < deadline:
                dispatch = (
                    dispatch_for({**binding, "machine": machine})
                    if dispatch_for is not None else None
                )
                agent_result, pane_result = await asyncio.gather(
                    call(machine, "agent", "get", binding["pane_id"]),
                    call(machine, "pane", "get", binding["pane_id"]),
                )
                agent = agent_result.get("result", {}).get("agent", {})
                pane = pane_result.get("result", {}).get("pane", {})
                observation = herdr.binding_observation(binding, pane, agent)
                if observation["binding"] == binding:
                    native = await claude_questions.observe_native(binding, deadline)
                    if native is not None:
                        observation.update(state="blocked", question=native)
                    if (
                        observation["state"] == "blocked"
                        and wait_state.question_identity(observation.get("question")) is None
                    ):
                        # A repeated sample can lack identity without emitting an Event.
                        gap_targets.add(index)
                contexts[index], events = wait_state.observe(
                    contexts[index], observation, dispatch=dispatch
                )
                await notify(index, events)
                if events:
                    pending.extend(events)
                    wake.set()
                if events or stopping:
                    return
                if observation["state"] == "working":
                    remaining = min(2, deadline - time.monotonic())
                    if remaining <= 0:
                        return
                    started = time.monotonic()
                    await call(
                        machine,
                        "agent",
                        "wait",
                        binding["pane_id"],
                        "--timeout",
                        str(max(1, int(remaining * 1000))),
                    )
                    # Early native returns must not turn stale working snapshots
                    # into a subprocess heartbeat.
                    await asyncio.sleep(
                        max(0, min(started + remaining, deadline) - time.monotonic())
                    )
                else:
                    await asyncio.sleep(min(2, max(0, deadline - time.monotonic())))
        except (LbError, TimeoutError, ValueError, TypeError, AttributeError):
            if time.monotonic() >= deadline:
                return
            errors.add(index)
            if contexts[index]["reported"] == "unavailable":
                return
            contexts[index].update(reported="unavailable", state="unknown", armed=False)
            contexts[index]["sequence"] += 1
            pending.append(
                {
                    "event_id": f"unavailable-{index}-{contexts[index]['sequence']}",
                    "binding": binding,
                    "kind": "unavailable",
                    "state": "unknown",
                    "correlation": "lost",
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            await notify(index, [pending[-1]])
            wake.set()

    workers = []
    notices = []
    try:
        if not pending and not interruption.requested.is_set():
            order = sorted(
                range(len(targets)), key=lambda i: contexts[i]["reported"] is not None
            )
            workers = [asyncio.create_task(worker(i, targets[i])) for i in order]
            notices = [
                asyncio.create_task(event.wait())
                for event in (wake, interruption.requested)
            ]
            await asyncio.wait(
                notices,
                timeout=max(0, deadline - time.monotonic()),
                return_when=asyncio.FIRST_COMPLETED,
            )
    finally:
        stopping = True
        tasks = [*workers, *scopes.values(), *notices]
        # A sampled delta must finish its bounded commit before the listener can end.
        for task in tasks:
            if task not in committing:
                task.cancel()
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)
    interrupted = interruption.signum
    cleanup_errors = [
        str(outcome) for outcome in outcomes if isinstance(outcome, Exception)
    ]
    events, retained = pending[:32], pending[32:]
    unresolved = unresolved_events([*unresolved, *events], targets)
    reason = (
        "interrupted"
        if interrupted
        else "unavailable"
        if len(errors) == len(targets)
        else "change"
        if events
        else "timeout"
    )
    next_input = {
        "targets": targets,
        "unresolved_events": unresolved,
        "after": base64.b64encode(
            encoded({"contexts": contexts, "events": retained})
        ).decode(),
    }
    result = {
        "reason": reason,
        "events": events,
        "unresolved_events": unresolved,
        "pending": [
            t["binding"]
            for t in targets
            if t["binding"] not in [e["binding"] for e in events]
        ],
        "next_input": next_input,
        **question_gap(gap_targets),
    }
    if cleanup_errors:
        result["cleanup_errors"] = cleanup_errors
    if len(encoded(result)) > LIMIT:
        raise LbError("complete result exceeds size limit", EXIT_USAGE)
    return Result(
        result,
        code=128 + int(interrupted)
        if interrupted
        else 1
        if reason == "unavailable" or cleanup_errors
        else 0,
    )


def wait(
    root,
    input_file=None,
    timeout=None,
    log=None,
    token=None,
    stream=False,
    dry_run=False,
):
    if log is not None:
        if input_file is not None:
            raise LbError("managed wait forbids --input-file", EXIT_USAGE)
        if token is None:
            raise LbError("managed wait requires --expect-version", EXIT_USAGE)
        return managed_wait(root, log, timeout, token, dry_run, stream=stream)
    if stream or token is not None or dry_run:
        raise LbError(
            "--stream/--expect-version/--dry-run require managed --log", EXIT_USAGE
        )
    if input_file is None:
        raise LbError("raw wait requires --input-file", EXIT_USAGE)
    try:
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        path = safe_path(root_path(root), input_file, field="--input-file")
        with path.open("rb") as handle:
            raw = handle.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("wait input exceeds size limit")
        targets, contexts, pending, unresolved = validate(json.loads(raw))
    except (ValueError, TypeError, KeyError) as exc:
        raise LbError(str(exc), EXIT_USAGE) from exc
    return asyncio.run(observe_all(targets, contexts, pending, unresolved, timeout))


async def commit_with_retry(commit, deadline, interruption, failure):
    while True:
        try:
            return commit()
        except WriterBusy as exc:
            remaining = deadline - time.monotonic()
            if remaining > 0 and not interruption.requested.is_set():
                try:
                    await asyncio.wait_for(
                        interruption.requested.wait(), min(0.025, remaining)
                    )
                except TimeoutError:
                    if (
                        time.monotonic() < deadline
                        and not interruption.requested.is_set()
                    ):
                        continue
            boundary = (
                "interrupted" if interruption.requested.is_set() else "deadline elapsed"
            )
            raise LbError(
                f"{exc.message}; {failure} ({boundary}); reread monitoring context",
                exc.code,
            ) from exc


def restore_question_identity(cursor, events):
    """Recover only the question emitted at this exact cursor position."""
    import copy

    result = copy.deepcopy(cursor)
    result.pop("question_identity", None)
    if cursor["state"] != "blocked" or cursor["reported"] != "needs_input":
        return result
    expected = wait_state.event_id(cursor["binding"], cursor["sequence"], "needs_input")
    matches = [
        event["observation"] for event in events
        if event["observation"].get("event_id") == expected
        and event["observation"].get("binding") == cursor["binding"]
        and event["observation"].get("state") == "blocked"
        and event["observation"].get("kind") == "needs_input"
    ]
    if len(matches) == 1:
        identity = wait_state.question_identity(matches[0].get("question"))
        if identity is not None:
            result["question_identity"] = identity
    return result


def managed_wait(root, log, timeout, token, dry_run, *, stream=False):
    import copy
    import hashlib
    import uuid

    from logbook_cli import observation, unified
    from logbook_cli.document import EXIT_REFUSED
    from logbook_cli.render import emit_jsonl
    from logbook_cli.services.common import load

    if not math.isfinite(timeout) or timeout <= 0:
        raise LbError("timeout must be finite and positive", EXIT_USAGE)
    deadline = time.monotonic() + timeout
    doc = load(root, log, load_dependencies=False)
    initial, current = observation.read(doc)
    if initial is None:
        raise LbError("observation_not_configured: configure before wait", EXIT_REFUSED)
    if current != token:
        raise LbError("version_conflict: reread observation context", EXIT_REFUSED)
    if not initial["targets"]:
        with nullcontext() if dry_run else observation.listener_lock(doc, create=True):
            value, latest = observation.read(doc)
            if latest != token or value is None or value["targets"]:
                raise LbError(
                    "version_conflict: reread monitoring context", EXIT_REFUSED
                )
            result = {
                "reason": "no_targets",
                "invocation_id": None,
                "new_events": [],
                "unresolved_events": [
                    e for e in value["events"] if e["handling"] != "resolved"
                ],
                "pending_answers": [
                    a
                    for a in value["answers"]
                    if a["status"] in {"unknown", "submitted"}
                ],
                "version_token": latest,
                "dry_run": dry_run,
            }
            if stream:
                emit_jsonl(
                    {
                        "type": "listener_end",
                        "reason": "no_targets",
                        "invocation_id": None,
                        "version_token": latest,
                    }
                )
            return Result(result)
    if dry_run:
        observation.admit(initial)
        return Result({"dry_run": True, "version_token": current})
    invocation = uuid.uuid4().hex
    targets = copy.deepcopy(initial["targets"])
    contexts = [
        restore_question_identity(cursor, initial["events"])
        for cursor in initial["cursors"]
    ]
    run_path = observation.scope(doc) if getattr(doc, "markdown_authority", False) else None
    new_events = []
    failures = []
    gap_targets = set()

    def start(value):
        previous = value.get("listener", {})
        if previous.get("status") == "active":
            binding = targets[0]["binding"]
            digest = hashlib.sha256(encoded(binding)).hexdigest()
            gap = {
                "id": value["id"]
                + ":"
                + digest
                + ":gap-"
                + str(previous.get("invocation_id")),
                "observation": {
                    "event_id": "gap-" + str(previous.get("invocation_id")),
                    "kind": "observation_gap",
                    "state": "unknown",
                    "correlation": "lost",
                    "binding": copy.deepcopy(binding),
                    "abandoned_invocation": previous.get("invocation_id"),
                },
                "handling": "pending",
                "history": [],
            }
            value["events"].append(gap)
            new_events.append(copy.deepcopy(gap))
        value["listener"] = {
            "invocation_id": invocation,
            "status": "active",
            "generation": value.get("listener", {}).get("generation", 0) + 1,
        }

    commit_failed = False

    def require_listener(value):
        if value.get("listener") != started["listener"] or value["targets"] != targets:
            raise LbError(
                "invalid_transition: listener generation changed", EXIT_REFUSED
            )

    async def sample(index, cursor, events):
        nonlocal commit_failed
        cursor, events = copy.deepcopy((cursor, events))
        # The atomically saved Event owns question identity. Keep durable cursors
        # readable by clients predating question-aware notification deduplication.
        cursor.pop("question_identity", None)
        added = []

        def merge(value):
            require_listener(value)
            value["cursors"][index] = copy.deepcopy(cursor)
            existing = {event["id"] for event in value["events"]}
            added.clear()
            for event in events:
                binding = hashlib.sha256(encoded(event["binding"])).hexdigest()
                key = value["id"] + ":" + binding + ":" + event["event_id"]
                if key not in existing:
                    saved = {
                        "id": key,
                        "observation": copy.deepcopy(event),
                        "handling": "pending",
                        "history": [],
                    }
                    value["events"].append(saved)
                    existing.add(key)
                    added.append(saved)

        try:
            value, committed_token = await commit_with_retry(
                lambda: observation._change(doc, None, merge),
                deadline,
                interruption,
                "sampled cursor or event was not saved",
            )
        except Exception as exc:
            commit_failed = True
            failures.append(exc)
            raise RuntimeError("observation commit failed") from exc
        try:
            new_events.extend(copy.deepcopy(added))
            if stream:
                for event in added:
                    emit_event(value, event, committed_token)
        except Exception as exc:
            failures.append(exc)
            raise RuntimeError("observation output failed") from exc

    def emit_event(value, event, version):
        emit_jsonl(
            {
                "type": "event",
                "observation_id": value["id"],
                "invocation_id": invocation,
                "event_key": event["id"],
                "kind": event["observation"]["kind"],
                "target_key": hashlib.sha256(
                    encoded(event["observation"]["binding"])
                ).hexdigest(),
                "version_token": version,
            }
        )

    def finish(value):
        require_listener(value)
        value["listener"]["status"] = "ended"

    async def observe():
        while True:
            result = await observe_all(
                targets,
                contexts,
                [],
                [],
                max(0, deadline - time.monotonic()),
                sample,
                interruption=interruption,
                dispatch_for=dispatch_for if run_path is not None else None,
            )
            if failures:
                raise failures[0]
            gap_targets.update(result.value.get("capability_gap_targets", []))
            if (
                not stream
                or time.monotonic() >= deadline
                or result.value["reason"] in {"interrupted", "unavailable"}
            ):
                return result

    def dispatch_for(binding):
        # Read before the native probe so an older snapshot cannot settle a new send.
        run = unified.read(run_path, doc.root)
        return run["execution"].get("monitoring_dispatches", {}).get(unified.digest(binding))

    async def finish_listener():
        return await commit_with_retry(
            lambda: observation._change(doc, None, finish),
            deadline,
            interruption,
            "listener end was not saved",
        )

    async def run_listener():
        nonlocal started, interruption
        with wait_signals() as interruption:
            started, started_token = observation._change(
                doc, token, start, new_work=True
            )
            try:
                if stream:
                    for event in new_events:
                        emit_event(started, event, started_token)
                result = await observe()
            except Exception as exc:
                # An unsaved sample leaves an active marker for abandoned-gap recovery.
                if not commit_failed:
                    try:
                        await finish_listener()
                    except Exception as end_error:
                        raise exc from end_error
                raise
            value, current = await finish_listener()
            if interruption.signum:
                result.value["reason"] = "interrupted"
                result.code = 128 + interruption.signum
            return result, value, current

    started = None
    interruption = None
    with observation.listener_lock(doc, create=True):
        result, value, current = asyncio.run(run_listener())
    gap = question_gap(gap_targets)
    if stream:
        emit_jsonl(
            {
                "type": "listener_end",
                "observation_id": value["id"],
                "invocation_id": invocation,
                "reason": "cancelled"
                if result.value["reason"] == "interrupted"
                else "failed"
                if result.code
                else "timeout",
                "version_token": current,
                **gap,
            }
        )
    return Result(
        {
            "reason": "change"
            if new_events and result.value["reason"] == "timeout" and not stream
            else result.value["reason"],
            "invocation_id": invocation,
            "new_events": new_events,
            "unresolved_events": [
                event for event in value["events"] if event["handling"] != "resolved"
            ],
            "pending_answers": [
                answer
                for answer in value["answers"]
                if answer["status"] in {"unknown", "submitted"}
            ],
            "version_token": current,
            **gap,
        },
        code=result.code,
    )
