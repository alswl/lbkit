"""Detached Herdr listener and an identity-bound durable receipt producer."""

import asyncio
import fcntl
import json
import os
import signal
import tempfile
import threading
import time
from contextlib import (
    ExitStack,
    asynccontextmanager,
    contextmanager,
    nullcontext,
    suppress,
)
from datetime import datetime, timezone
from pathlib import Path

from logbook_cli import observation, records, unified, wait_state
from logbook_cli.adapters import herdr, herdr_events, watch
from logbook_cli.adapters.monitoring_wake import watch_journal
from logbook_cli.bootstrap import cli_identity
from logbook_cli.document import EXIT_REFUSED, EXIT_USAGE, LbError
from logbook_cli.services import (
    agent_observation,
    agent_wait,
    async_monitoring,
    captain_handoff,
)
from logbook_cli.services.common import load
from logbook_cli.services.task_coordination import native_binding

RECEIPT_KINDS = {
    "completed": "settled",
    "blocked": "blocked",
    "needs_input": "needs_input",
}
WORK_COUNTERS = (
    "subscription_startup_frames",
    "subscription_live_frames",
    "inbox_herdr_probe_attempts",
    "startup_observations",
    "event_observations",
    "owner_checks",
    "journal_hints",
    "control_rechecks",
    "receipt_signals",
    "delivery_rechecks",
    "native_gate_checks",
    "native_submissions",
    "direct_wait_checks",
    "deadline_firings",
)


def now():
    return datetime.now(timezone.utc).isoformat()


def append(value, index, key, kind, *, occurred_at=None, **facts):
    """Stable source keys survive retries, same-state updates and listener restarts."""
    cursor = value["cursors"][index]
    binding = cursor["binding"]
    event = {
        "event_id": key,
        "binding": binding,
        "kind": kind,
        "state": cursor["state"],
        "correlation": "lost" if kind == "observation_gap" else "observed",
        "observed_at": now(),
        **facts,
    }
    if occurred_at is not None:
        event["occurred_at"] = occurred_at
    # Keep deduplication independent of the current cursor state and receipt time.
    existing = next(
        (
            saved
            for saved in value["events"]
            if saved["observation"].get("binding") == binding
            and saved["observation"].get("event_id") == key
        ),
        None,
    )
    if existing is not None:
        for field in ("kind", "occurred_at", *facts):
            if existing["observation"].get(field) != event.get(field):
                raise LbError("conflicting observation event replay", EXIT_REFUSED)
        return existing["id"], False
    saved = observation.record_sample(
        value, index, cursor | {"sequence": cursor["sequence"] + 1}, [event]
    )
    return saved[0]["id"], True


def position_discontinuous(before, after):
    return before is not None and (
        before["terminal_id"] != after["terminal_id"]
        or before["state_change_seq"] > after["state_change_seq"]
    )


def mark_gap(value, generation, *, continuity=None):
    for index in range(len(value["targets"])):
        binding = value["cursors"][index]["binding"]
        key = f"herdr-gap:{generation}"
        if any(
            row["observation"].get("event_id") == key
            and row["observation"].get("binding") == binding
            for row in value["events"]
        ):
            continue
        append(value, index, key, "observation_gap", source="herdr_subscription")
        value["events"][-1]["gap_start"] = {
            "at": now(),
            "position": observation.source_position(value, binding).get(
                "native_position"
            ),
        }
        if continuity:
            value["events"][-1]["gap_start"]["continuity"] = continuity


def record_due(value, holder, instant):
    deadline_at = holder["deadline_at"]
    if deadline_at is not None and async_monitoring.date(deadline_at) <= instant:
        for index in range(len(value["targets"])):
            append(
                value,
                index,
                f"deadline:{holder['epoch']}",
                "deadline",
                occurred_at=deadline_at,
                source="inbox_deadline",
            )


def finish_lifecycle(value, holder, *, gap, state, reason):
    """Retain terminal evidence even when a legacy writer used the last Event slot."""
    instant = datetime.now(timezone.utc)
    legacy_tail = async_monitoring.legacy_stop_tail(value, holder)
    gap = gap or legacy_tail
    terminal = holder | {"state": state, "reason": reason, "endpoint": None}
    events, cursors = value["events"], value["cursors"]
    candidate = value | {
        "events": events.copy(),
        "cursors": cursors.copy(),
        "inbox": terminal,
    }
    if gap:
        mark_gap(
            candidate,
            holder["generation"],
            continuity="legacy_subscription_unverified" if legacy_tail else None,
        )
    if holder["established"]:
        record_due(candidate, holder, instant)
    try:
        observation.admit(candidate, new_work=False)
    except LbError as exc:
        if state != "stopped" or not exc.message.startswith(
            "capacity_exceeded: completion space"
        ):
            raise
        saved = value.get("saturated_exit")
        if saved and saved["generation"] != holder["generation"]:
            if observation.compact_gap_pending(value):
                raise
            archive = {"exit": saved}
            if "saturated_exit_reconciliation" in value:
                archive["reconciliation"] = value.pop("saturated_exit_reconciliation")
            value["saturated_exit_history"] = [
                *value.get("saturated_exit_history", []),
                archive,
            ]
        deadline = holder["deadline_at"]
        positions = {}
        for target in value["targets"]:
            binding = target["binding"]
            position = observation.source_position(value, binding).get(
                "native_position"
            )
            positions[unified.digest(binding)] = (
                {
                    "terminal_sha256": unified.digest(position["terminal_id"]),
                    "state_change_seq": position["state_change_seq"],
                }
                if position
                else None
            )
        value["saturated_exit"] = {
            "generation": holder["generation"],
            "revision": holder["revision"],
            "epoch": holder["epoch"],
            "at": instant.isoformat(),
            "gap": gap,
            "due_at": deadline
            if deadline and async_monitoring.date(deadline) <= instant
            else None,
            "targets_sha256": unified.digest(value["targets"]),
            "positions": positions,
        }
        if legacy_tail:
            value["saturated_exit"]["continuity"] = "legacy_subscription_unverified"

    else:
        value.update(events=candidate["events"], cursors=candidate["cursors"])
    holder.update(terminal)


def receipt_fields(payload):
    required = {"operation_id", "receipt_id", "kind", "occurred_at"}
    if not isinstance(payload, dict) or not isinstance(payload.get("kind"), str):
        raise LbError("invalid monitoring receipt", EXIT_USAGE)
    if payload["kind"] == "needs_input":
        required |= {"question_id", "revision"}
    if set(payload) != required or payload["kind"] not in RECEIPT_KINDS:
        raise LbError("invalid monitoring receipt fields", EXIT_USAGE)
    if any(
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 256
        or any(ord(char) < 32 for char in value)
        for value in payload.values()
    ):
        raise LbError(
            "receipt fields must be nonempty bounded single lines", EXIT_USAGE
        )
    records.observed(payload["occurred_at"])
    key = unified.digest(
        {
            "operation_id": payload["operation_id"],
            **(
                {name: payload[name] for name in ("question_id", "revision")}
                if payload["kind"] == "needs_input"
                else {"receipt_id": payload["receipt_id"]}
            ),
        }
    )
    return "receipt:" + key


def producer_binding(value):
    caller = captain_handoff.caller()
    pane, identity = captain_handoff.live_agent(
        caller["server"], os.environ["HERDR_PANE_ID"]
    )
    if caller["session_id"] != identity["session_id"]:
        raise LbError("producer native session changed", EXIT_REFUSED)
    observed = {
        "machine": "local",
        "server": caller["server"],
        **{key: pane.get(key) for key in ("workspace_id", "tab_id", "pane_id")},
        **{key: identity[key] for key in ("agent_id", "session_id")},
    }
    matches = [
        i
        for i, item in enumerate(value.get("targets", []))
        if item["binding"] == observed
    ]
    if len(matches) != 1:
        raise LbError("receipt caller is not the enrolled target", EXIT_REFUSED)
    return matches[0], observed, caller["socket"]


def operation_attribution(run, binding, operation_id):
    execution = run["execution"]
    operation = execution.get("operations", {}).get(operation_id, {})
    request = operation.get("request", {})
    task = execution.get("tasks", {}).get(request.get("task_id"), {})
    original = task.get("execution_bindings", {}).get(request.get("binding_id"))
    pickup = operation.get("herdr_pickup", {})
    if (
        operation.get("provenance") != "adapter"
        or original is None
        or request.get("run_id") != run.get("identity", {}).get("run_id")
        or request.get("binding_digest") != unified.digest(original)
        or request.get("session_id") != binding["session_id"]
        or native_binding(original) != binding
    ):
        raise LbError(
            "receipt requires this target's submitted original operation", EXIT_REFUSED
        )
    if operation.get("outcome") == "not_submitted" or pickup.get("revoked") is not None:
        return "disputed"
    if operation.get("outcome") != "submitted" or (
        request.get("delivery") == "herdr_claim" and not pickup.get("started")
    ):
        return "pending"
    return "confirmed"


def require_operation(run, binding, operation_id):
    if operation_attribution(run, binding, operation_id) != "confirmed":
        raise LbError(
            "receipt requires this target's submitted original operation", EXIT_REFUSED
        )


def refresh_receipts(value, run):
    for event in value["events"]:
        if event.get("attribution") not in {"pending", "disputed"}:
            continue
        fact = event["observation"]
        try:
            event["attribution"] = operation_attribution(
                run, fact["binding"], fact["operation_id"]
            )
        except LbError:
            # Missing or temporarily unreadable authority is not a terminal refusal.
            event["attribution"] = "pending"


def signal_receipts(doc, monitoring):
    if monitoring and any(
        event.get("attribution") in {"pending", "disputed"}
        for event in monitoring["events"]
    ):
        async_monitoring.control(monitoring.get("inbox", {}), b"rescan", timeout=0.5)


def receipt(root, log, input_file, token, generation):
    doc = load(root, log, load_dependencies=False)
    value, current = async_monitoring.snapshot(doc)
    if current != token:
        raise LbError("version_conflict: reread monitoring context", EXIT_REFUSED)
    holder = async_monitoring.owned(value, generation)
    if holder["build"] != cli_identity().implementation:
        raise LbError("receipt producer build differs from the inbox", EXIT_REFUSED)
    payload = agent_observation._input(doc, input_file)
    key = receipt_fields(payload)
    index, binding, server_socket = producer_binding(value)
    if server_socket != holder["owner"]["socket"]:
        raise LbError("receipt producer Herdr server changed", EXIT_REFUSED)

    def guard(run):
        async_monitoring.require_scope(run, holder["scope"])
        latest = operation_attribution(run, binding, payload["operation_id"])
        if attribution == "confirmed" and latest != "confirmed":
            raise LbError(
                "original operation changed; reread its evidence", EXIT_REFUSED
            )

    run = async_monitoring.run_scope(doc)
    async_monitoring.require_scope(run, holder["scope"])
    attribution = operation_attribution(run, binding, payload["operation_id"])

    result = {}

    def commit(current):
        owner = async_monitoring.owned(current, generation)
        if (
            owner["state"] not in {"ready", "failed"}
            or not owner["established"]
            or owner["revision"] != current["revision"]
        ):
            raise LbError("inbox is not accepting receipts", EXIT_REFUSED)
        if current["targets"][index]["binding"] != binding:
            raise LbError("receipt target changed", EXIT_REFUSED)
        kind = RECEIPT_KINDS[payload["kind"]]
        facts = {"operation_id": payload["operation_id"], "source": "bound_receipt"}
        if kind == "needs_input":
            facts.update(
                reported_question={
                    "id": payload["question_id"],
                    "revision": payload["revision"],
                },
                capability_gap=wait_state.QUESTION_GAP,
            )
        else:
            facts["receipt_id"] = payload["receipt_id"]
        event_id, added = append(
            current, index, key, kind, occurred_at=payload["occurred_at"], **facts
        )
        event = next(row for row in current["events"] if row["id"] == event_id)
        if added or event.get("attribution") in {"pending", "disputed"}:
            event["attribution"] = attribution
        result.update(
            event_id=event_id,
            replay=not added,
            attribution=event.get("attribution", attribution),
        )

    value, version = observation._change(doc, token, commit, guard=guard)
    # This wake is only a hint to a local listener. If absent or lost, the
    # committed Event is already visible through monitoring context.
    needs_signal = any(
        event["id"] == result["event_id"] and event["handling"] == "pending"
        for event in value["events"]
    )
    return result | {
        "version_token": version,
        "listener_notified": needs_signal
        and async_monitoring.control(
            value["inbox"], b"receipt " + result["event_id"].encode(), timeout=0.5
        ),
    }


@contextmanager
def control_endpoint(root):
    # Darwin sockaddr_un has 104 bytes including the terminator.
    base = Path(tempfile.gettempdir())
    for directory, prefix, name in (
        (base, "lb-inbox-", "control"),
        (base, ".w-", "s"),
        (root, ".w-", "s"),
        (Path("/tmp"), "lb-inbox-", "control"),
    ):
        if len(os.fsencode(directory / (prefix + "XXXXXXXX") / name)) < 104:
            with ExitStack() as resources:
                try:
                    private = resources.enter_context(
                        tempfile.TemporaryDirectory(prefix=prefix, dir=directory)
                    )
                except OSError:
                    continue
                yield Path(private) / name
                return
    raise LbError("No usable control socket directory", EXIT_REFUSED)


class TerminalBinding(LbError):
    """Do not renew a host wait on an invalidated recipient."""


class Inbox:
    def __init__(self, doc, generation, lock_fd):
        self.doc = doc
        self.generation = generation
        self.lock_fd = lock_fd
        value, _ = async_monitoring.snapshot(doc)
        self.holder = async_monitoring.owned(value, generation)
        if self.holder["revision"] != value["revision"]:
            raise LbError("monitoring target revision changed", EXIT_REFUSED)
        self.targets = value["targets"]
        self.collectors = watch.collectors(self.holder, self.targets)
        self.terminal = {
            i
            for i, cursor in enumerate(value.get("cursors", []))
            if "watch_policy" in self.holder
            and observation._terminal_binding(self.targets[i], cursor, value["events"])
        }
        for index in self.terminal:
            c = self.collectors[index]
            c.failed = True
            if c.mode == "auto":
                c.pin("subscribe")
        self.panes = {
            collector.binding["pane_id"]: index
            for index, collector in enumerate(self.collectors)
            if not collector.failed and collector.mode in ("auto", "subscribe")
        }
        owner_pane = self.holder["owner"]["pane_id"]
        if self.panes or self.holder.get("wake") or any(
            c.mode == "subscribe" and c.binding["pane_id"] == owner_pane
            for c in self.collectors
        ):
            self.panes.setdefault(owner_pane, None)
        self.retry = [asyncio.Event() for _ in self.collectors]
        self.reopen = asyncio.Event()
        self.disconnected = False
        self.hints = asyncio.Queue(maxsize=128)
        self.stopping = asyncio.Event()
        self.faulted = threading.Event()
        self.admission = threading.Lock()
        self.failed_bindings = [self.collectors[i].binding for i in self.terminal]
        self.rescan = asyncio.Event()
        self.recheck = False
        self.start_positions = {}
        self.start_samples = {}
        self.subscription_ready = False
        self.journal_watches = {}
        self.stop_connections = []
        self.failure = "listener_setup_failed"
        self.counter_lock = threading.Lock()
        self.counters = dict.fromkeys(WORK_COUNTERS, 0)

    def count(self, name):
        with self.counter_lock:
            self.counters[name] += 1

    def measurements(self, current=None):
        with self.counter_lock:
            result = {
                "schema": 1,
                "generation": self.generation,
                "monotonic_ns": time.monotonic_ns(),
                "periodic_sampling": any(c.mode == "poll" for c in self.collectors),
                "counters": self.counters.copy(),
            }
        if "watch_policy" in self.holder:
            current = current or {}
            result["targets"] = [
                c.describe()
                | {
                    "session_id": c.binding["session_id"],
                    "requires_new_binding": any(
                        row.get("binding") == c.binding
                        and (
                            row.get("reported") in ("identity_changed", "exited")
                            or row.get("state") == "exited"
                        )
                        for row in current.get("cursors", [])
                    ),
                    "source_position": observation.source_position(current, c.binding),
                    "open_gaps": sum(
                        e["observation"]["binding"] == c.binding
                        and e["observation"]["kind"] == "observation_gap"
                        and e["handling"] != "resolved"
                        for e in current.get("events", [])
                    ),
                }
                for c in self.collectors
            ]
        return result

    async def modify(self, update, *, enforce_scope=True):
        def mutate(value):
            holder = async_monitoring.owned(value, self.generation)
            if value["targets"] != self.targets:
                raise LbError("monitoring target set changed", EXIT_REFUSED)
            update(value, holder)

        def guard(run):
            async_monitoring.require_scope(run, self.holder["scope"])

        def publish():
            with self.admission:
                return observation._change(
                    self.doc, None, mutate, guard=guard if enforce_scope else None
                )

        return await agent_wait.commit_with_retry(
            publish,
            time.monotonic() + 2,
            agent_wait.Interruption(),
            "inbox event or lifecycle change was not saved",
        )

    async def probe(self, *args):
        self.count("inbox_herdr_probe_attempts")
        return await herdr.invoke_bounded(
            "local",
            *args,
            server=self.holder["owner"]["server"],
            deadline=time.monotonic() + 4,
            output_limit=256 * 1024,
        )

    async def native(self, pane_id):
        pane, agent = await asyncio.gather(
            self.probe("pane", "get", pane_id),
            self.probe("agent", "get", pane_id),
        )
        return pane["result"]["pane"], agent["result"]["agent"]

    async def validate_owner(self):
        self.count("owner_checks")
        self.failure = "coordinator_identity_unverified"
        async_monitoring.require_scope(
            async_monitoring.run_scope(self.doc), self.holder["scope"]
        )
        owner = self.holder["owner"]
        current = (await self.probe("status", "--json"))["server"]
        if (
            current.get("running") is not True
            or current.get("compatible") is not True
            or (current.get("session") or "default") != owner["server"]
            or str(Path(current["socket"]).resolve()) != owner["socket"]
        ):
            raise LbError("Herdr server changed", EXIT_REFUSED)
        pane, agent = await self.native(owner["pane_id"])
        session, gap = herdr.session_identity(pane, agent)
        if any(
            pane.get(key) != owner[key] for key in ("workspace_id", "tab_id", "pane_id")
        ) or any(
            (
                gap,
                session != owner["session_id"],
                agent.get("agent") != owner["runtime"],
            )
        ):
            raise LbError("Original coordinator is no longer bound", EXIT_REFUSED)

    async def target_observation(self, index):
        self.failure = "target_identity_unverified"
        binding = self.targets[index]["binding"]
        pane, agent = await self.native(binding["pane_id"])
        return herdr.binding_observation(binding, pane, agent)

    async def verify_target(self, index):
        observed = await self.target_observation(index)
        if observed["binding"] != self.targets[index]["binding"]:
            raise LbError("Observed target identity changed", EXIT_REFUSED)

    async def for_targets(self, operation):
        for start in range(0, len(self.targets), 8):
            async with asyncio.TaskGroup() as group:
                for index in range(start, min(start + 8, len(self.targets))):
                    if index not in self.terminal:
                        group.create_task(operation(index))

    async def sample(self, index, *, initializing=False):
        self.count("startup_observations" if initializing else "event_observations")
        binding = self.targets[index]["binding"]
        observed = await self.target_observation(index)
        if initializing:
            if observed["binding"] != binding or observed["state"] == "exited":
                self.failure = (
                    "target_requires_reconfiguration:" + binding["session_id"]
                )
                raise TerminalBinding("Stop and reconfigure this target", EXIT_REFUSED)
            collector = self.collectors[index]
            if collector.mode == "wait":
                try:
                    await collector.wait(observed["state"], probe=True)
                except (LbError, ValueError, TypeError, KeyError):
                    self.failure = "wait_unavailable:" + binding["session_id"]
                    raise
            self.start_samples[index] = observed
            if (position := wait_state.native_position(observed)) is not None:
                self.start_positions[unified.digest(binding)] = {
                    "at": now(),
                    "position": position,
                }
            return

        terminal = observed["binding"] != binding or observed["state"] == "exited"
        if terminal and "watch_policy" in self.holder:
            self.fence_binding(binding)
            self.terminal.add(index)
            # A shared pane still carries owner checks after its target retires.
            pane = binding["pane_id"]
            if pane == self.holder["owner"]["pane_id"] and self.panes.get(pane) == index:
                self.panes[pane] = None

        def update(value, holder):
            if holder["state"] == "ready" and not self.faulted.is_set():
                self.record_observation(value, holder, index, observed)

        await self.modify(update)
        if terminal:
            raise TerminalBinding("Observed target identity changed", EXIT_REFUSED)

        return observed

    def record_observation(self, value, holder, index, observed, *, detect_gap=True):
        binding = self.targets[index]["binding"]
        position = wait_state.native_position(observed)
        cursor = value["cursors"][index]
        if (
            cursor.get("reported") in {"identity_changed", "exited"}
            or cursor.get("state") == "exited"
        ):
            if "watch_policy" in holder:
                raise TerminalBinding(
                    "Terminal cursor requires a new verified binding", EXIT_REFUSED
                )
            return
        if observed["binding"] != binding:
            key = wait_state.event_id(
                binding, cursor["sequence"] + 1, "identity_changed"
            )
            append(value, index, key, "identity_changed", source="herdr_subscription")
            value["cursors"][index].update(reported="identity_changed", armed=False)
            return
        if observed["state"] == "exited" and "watch_policy" in holder:
            key = wait_state.event_id(binding, cursor["sequence"] + 1, "exited")
            append(value, index, key, "exited", source="herdr_subscription")
            value["cursors"][index].update(
                reported="exited", state="exited", armed=False
            )
            return
        state = wait_state.normalized(observed["state"])
        updated = cursor | {
            "state": state,
            "observed": True,
            "armed": state == "working",
        }
        if position is not None:
            previous = observation.source_position(value, binding).get(
                "native_position"
            )
            if detect_gap and position_discontinuous(previous, position):
                append(
                    value,
                    index,
                    f"native-position-gap:{holder['generation']}:{cursor['sequence'] + 1}",
                    "observation_gap",
                    source="herdr_subscription",
                )
                value["events"][-1].update(
                    position_before=previous, position_after=position
                )
                updated["sequence"] = value["cursors"][index]["sequence"]
            observation.save_source_position(value, binding, native_position=position)
            if observed.get("completion_seq") == position["state_change_seq"] > 0:
                observation.save_source_position(
                    value, binding, native_completion=position
                )
        observation.record_sample(value, index, updated, [])

    def preserve_startup_positions(self, value, interrupted):
        if interrupted is None:
            return
        for row in value["events"]:
            fact = row["observation"]
            if (
                fact.get("source") != "herdr_subscription"
                or fact.get("event_id") != f"herdr-gap:{interrupted}"
                or row["handling"] == "resolved"
            ):
                continue
            binding = fact["binding"]
            observed = self.start_positions.get(unified.digest(binding))
            previous = observation.source_position(value, binding).get(
                "native_position"
            )
            if observed and position_discontinuous(previous, observed["position"]):
                row.setdefault(
                    "startup_position_change",
                    {
                        "generation": self.generation,
                        "at": observed["at"],
                        "before": previous,
                        "after": observed["position"],
                    },
                )

    async def transition_ready(self, endpoint):
        def update(value, holder):
            if holder["state"] != "starting" or self.faulted.is_set():
                raise LbError("Listener startup cancelled", EXIT_REFUSED)
            interrupted = holder["recovery_from"]
            self.preserve_startup_positions(value, interrupted)
            open_gap_bindings = {
                unified.digest(row["observation"]["binding"])
                for row in value["events"]
                if interrupted is not None
                and row["observation"].get("event_id") == f"herdr-gap:{interrupted}"
                and row["observation"].get("source") == "herdr_subscription"
                and row["handling"] != "resolved"
            }
            for index, observed in self.start_samples.items():
                self.record_observation(
                    value,
                    holder,
                    index,
                    observed,
                    detect_gap=unified.digest(observed["binding"])
                    not in open_gap_bindings,
                )
            if interrupted is not None:
                active = [sample["binding"] for sample in self.start_samples.values()]
                for row in value["events"]:
                    fact = row["observation"]
                    if (
                        fact.get("source") == "herdr_subscription"
                        and fact.get("event_id") == f"herdr-gap:{interrupted}"
                        and fact["binding"] in active
                        and "gap_end" not in row
                    ):
                        row["gap_end"] = self.start_positions.get(
                            unified.digest(fact["binding"]),
                            {"at": now(), "position": None},
                        )
            record_due(value, holder, datetime.now(timezone.utc))
            holder.update(
                state="ready",
                reason="listener_ready",
                endpoint=str(endpoint),
                established=True,
            )
            if "watch_policy" in holder:
                holder["watch_modes"] = [c.mode for c in self.collectors]
                if self.terminal:
                    holder["failed_targets"] = sorted(self.terminal)
                    holder["reason"] = "stop_and_reconfigure_terminal_targets"
            value["last_subscribed_generation"] = self.generation

        await self.modify(update)

    async def deadline(self):
        self.count("deadline_firings")

        def update(value, holder):
            if holder["state"] == "ready":
                record_due(value, holder, async_monitoring.date(holder["deadline_at"]))

        await self.modify(update)

    async def handle(self, reader, writer):
        stop = False
        try:
            request = await asyncio.wait_for(reader.readline(), 1)
            if not request:
                return
            current, _ = async_monitoring.snapshot(self.doc)
            holder = async_monitoring.owned(current, self.generation)
            if request == b"stop\n" and holder["state"] == "stopping":
                self.stop_connections.append(writer)
                self.request_stop()
                stop = True
            else:
                with self.admission:
                    if self.faulted.is_set() or holder["state"] != "ready":
                        return
                    if request == b"measure\n":
                        writer.write(
                            json.dumps(self.measurements(current)).encode() + b"\n"
                        )
                    elif request in {b"status\n", b"rescan\n", b"resume\n"} or (
                        request.startswith(b"receipt ")
                        and any(
                            event["id"].encode() == request[8:-1]
                            for event in current["events"]
                        )
                    ):
                        if request != b"status\n":
                            self.count(
                                "receipt_signals"
                                if request.startswith(b"receipt ")
                                else "control_rechecks"
                            )
                            if request == b"resume\n" and not self.resume_collectors():
                                return
                            self.recheck = True
                            self.rescan.set()
                        writer.write(b"ok\n")
                await writer.drain()
        except (OSError, TimeoutError, ValueError, LbError):
            pass
        finally:
            if not stop:
                writer.close()

    def revoke(self):
        with self.admission:
            self.faulted.set()

    def request_stop(self):
        self.revoke()
        self.stopping.set()
        self.reopen.set()

    @asynccontextmanager
    async def subscription_hints(self, reader, buffered):
        hints = self.hints
        for pane in buffered:
            hints.put_nowait(pane)
        reading = asyncio.create_task(self.read_stream(reader, hints))
        try:
            yield hints, reading
        finally:
            reading.cancel()
            await asyncio.gather(reading, return_exceptions=True)

    async def read_stream(self, reader, hints):
        if reader is None:
            await self.stopping.wait()
            return
        try:
            await self.consume_frames(reader, hints)
        except herdr_events.SubscriptionError:
            if (
                not self.subscription_ready
                or self.holder.get("wake")
                or not any(c.mode != "subscribe" for c in self.collectors)
            ):
                self.revoke()
                raise
        except Exception:
            self.revoke()
            raise

        # A manual mixed inbox can continue collecting the other modes.
        # Reattach only on explicit resume, using the original pinned socket.
        while not self.stopping.is_set():
            self.disconnected = True
            for index, collector in enumerate(self.collectors):
                if collector.mode == "subscribe":
                    await self.fail_target(index)
            await self.reopen.wait()
            self.reopen.clear()
            if self.stopping.is_set():
                return
            try:
                await self.validate_owner()
                async with self.stream() as (replacement, buffered):
                    self.disconnected = False
                    for i, c in enumerate(self.collectors):
                        if c.mode == "subscribe" and i not in self.terminal:
                            await hints.put((i,))
                    for pane in buffered:
                        if self.panes[pane] not in self.terminal:
                            await hints.put(pane)
                    await self.consume_frames(replacement, hints)
            except (LbError, OSError, KeyError, ValueError):
                continue

    async def consume_frames(self, reader, hints):
        while True:
            frame = await herdr_events.frame(reader)
            self.count(
                "subscription_live_frames"
                if self.subscription_ready
                else "subscription_startup_frames"
            )
            pane = herdr_events.pane_hint(frame, self.panes)
            if self.panes[pane] in self.terminal:
                continue
            try:
                hints.put_nowait(pane)
            except asyncio.QueueFull as exc:
                raise herdr_events.SubscriptionError(
                    "subscription_hint_overflow"
                ) from exc

    def resume_collectors(self):
        recoverable = [
            (i, c)
            for i, c in enumerate(self.collectors)
            if c.failed and i not in self.terminal
        ]
        pending = [
            i for i, c in recoverable if c.mode == "subscribe" and not self.disconnected
        ]
        if len(pending) > self.hints.maxsize - self.hints.qsize():
            return False
        if self.disconnected:
            self.reopen.set()
        for index, c in recoverable:
            if c.mode != "subscribe":
                self.retry[index].set()
            elif not self.disconnected and not self.hints.full():
                self.hints.put_nowait((index,))
        return True

    async def recover_target(self, index):
        if index in self.terminal:
            return None
        collector = self.collectors[index]
        try:
            await self.validate_owner()
            collector.queries += 1
            observed = await self.sample(index)
            if collector.mode == "wait":
                await collector.wait(observed["state"], probe=True)
        except (LbError, OSError, KeyError, ValueError, TypeError):
            return None
        if self.disconnected and collector.mode == "subscribe":
            return None

        def update(value, holder):
            if holder["state"] == "ready":
                failed = holder.get("failed_targets", [])
                if index in failed:
                    failed.remove(index)
                if not failed:
                    holder.pop("failed_targets", None)
                    holder["reason"] = "listener_ready"

        await self.modify(update)
        with self.admission:
            self.failed_bindings.remove(collector.binding)
            collector.failed = False
        # A second EOF can race the durable recovery write.
        if self.disconnected and collector.mode == "subscribe":
            await self.fail_target(index)
            return None
        if collector.mode == "poll":
            collector.advance(True)
        self.rescan.set()
        return observed

    async def pump(self, hints):
        try:
            while True:
                pane = await hints.get()
                if isinstance(pane, tuple):
                    (index,) = pane
                    if self.collectors[index].failed and not self.disconnected:
                        await self.recover_target(index)
                    continue
                await self.validate_owner()
                if (index := self.panes[pane]) is not None:
                    if self.collectors[index].failed:
                        continue
                    self.collectors[index].queries += 1
                    try:
                        await self.sample(index)
                    except (LbError, OSError, KeyError, ValueError):
                        if "watch_policy" not in self.holder:
                            raise
                        await self.fail_target(index)
                self.rescan.set()
        except Exception:
            self.revoke()
            raise

    async def subscription_baseline(self, reading):
        baseline = asyncio.create_task(
            self.for_targets(lambda index: self.sample(index, initializing=True))
        )
        stop = asyncio.create_task(self.stopping.wait())
        try:
            await asyncio.wait(
                {reading, baseline, stop}, return_when=asyncio.FIRST_COMPLETED
            )
            if reading.done():
                reading.result()
            if not self.stopping.is_set():
                baseline.result()
        finally:
            for task in (baseline, stop):
                task.cancel()
            await asyncio.gather(baseline, stop, return_exceptions=True)

    async def deliver(self):
        from logbook_cli.services import monitoring_wake

        while True:
            await self.rescan.wait()
            self.rescan.clear()
            self.count("delivery_rechecks")
            recheck, self.recheck = self.recheck, False
            self.watch_native_turns()

            def refresh(value, run):
                holder = async_monitoring.owned(value, self.generation)
                async_monitoring.require_scope(run, holder["scope"])
                if holder["state"] == "ready":
                    refresh_receipts(value, run)

            await agent_wait.commit_with_retry(
                lambda: observation.change_with_run(self.doc, refresh),
                time.monotonic() + 2,
                agent_wait.Interruption(),
                "receipt attribution was not saved",
            )
            task = asyncio.create_task(
                asyncio.to_thread(
                    monitoring_wake.send,
                    self.doc,
                    self.generation,
                    fence=(self.admission, self.faulted, self.failed_bindings),
                    recheck=recheck,
                    count=self.count,
                )
            )
            try:
                if await asyncio.shield(task):
                    self.rescan.set()
            except asyncio.CancelledError:
                # Do not acknowledge stop while an admitted native operation
                # still owns the transport fence.
                await asyncio.gather(task, return_exceptions=True)
                raise
            except (OSError, ValueError, LbError):
                # The intent, if committed, remains fenced as unknown.
                # A later event or explicit recovery may recheck pending work.
                continue

    def watch_native_turns(self):
        value, _ = async_monitoring.snapshot(self.doc)
        grant = async_monitoring.owned(value, self.generation).get("wake", {})
        leases = (
            [grant["registration"]]
            if grant.get("registration")
            else grant.get("candidates", ())
        )
        records = {
            lease["id"]: lease["native_journal"]
            for lease in leases
            if lease.get("native_journal")
        }
        for key in self.journal_watches.keys() - records.keys():
            self.journal_watches.pop(key).close()
        loop = asyncio.get_running_loop()
        for key in records.keys() - self.journal_watches.keys():
            with ExitStack() as watcher:
                try:
                    queue = watcher.enter_context(watch_journal(records[key]))
                    loop.add_reader(queue.fileno(), self.native_turn_hint, queue)
                except (AttributeError, OSError, LbError):
                    continue
                watcher.callback(loop.remove_reader, queue.fileno())
                self.journal_watches[key] = watcher.pop_all()

    def native_turn_hint(self, queue):
        try:
            changed = queue.control(None, 1, 0)
        except OSError:
            asyncio.get_running_loop().remove_reader(queue.fileno())
            changed = True
        if changed:
            self.count("journal_hints")
            self.recheck = True
            self.rescan.set()

    @asynccontextmanager
    async def stream(self):
        # Only a definite rejection before the baseline permits auto selection.
        if self.panes:
            opened = False
            try:
                active = {
                    pane: i for pane, i in self.panes.items() if i not in self.terminal
                }
                async with herdr_events.subscribe(
                    self.holder["owner"]["socket"], active, count=self.count
                ) as pair:
                    opened = True
                    for c in self.collectors:
                        if c.mode == "auto":
                            c.pin("subscribe")
                    reader, buffered = pair
                    yield reader, [
                        p for p in buffered if self.panes[p] not in self.terminal
                    ]
                    return
            except herdr_events.SubscriptionError as exc:
                if (
                    opened
                    or exc.reason != "subscription_rejected"
                    or self.holder.get("wake")
                    or any(c.mode == "subscribe" for c in self.collectors)
                ):
                    raise
                self.panes.clear()
                for c in self.collectors:
                    if c.mode == "auto":
                        c.pin("wait")
        yield None, []

    def fence_binding(self, binding):
        with self.admission:
            if binding not in self.failed_bindings:
                self.failed_bindings.append(binding)

    async def fail_target(self, index):
        collector = self.collectors[index]
        if collector.failed:
            return
        self.fence_binding(collector.binding)
        collector.failed = True

        def update(value, holder):
            if holder["state"] == "ready":
                holder["reason"] = "target_collection_failed"
                holder.setdefault("failed_targets", []).append(index)
                append(
                    value,
                    index,
                    f"collection-gap:{self.generation}:{index}:{value['cursors'][index]['sequence']}",
                    "observation_gap",
                    source="herdr_subscription",
                )

        try:
            await self.modify(update)
        except LbError as exc:
            if str(exc.message).startswith("capacity_exceeded"):
                self.failure = "target_gap_capacity_exceeded"
            raise
        self.rescan.set()

    async def collect(self, index, collector):
        if index in self.terminal:
            return
        previous = self.start_samples[index]
        failures = 0
        while not self.stopping.is_set():
            if collector.failed:
                await self.retry[index].wait()
                self.retry[index].clear()
                if self.stopping.is_set():
                    return
                recovered = await self.recover_target(index)
                if recovered is not None:
                    previous, failures = recovered, 0
                continue
            try:
                previous, changed = await collector.next_sample(
                    previous, lambda: self.sample(index)
                )
            except TerminalBinding:
                await self.fail_target(index)
                continue
            except (OSError, TimeoutError, LbError):
                if failures >= 3:
                    await self.fail_target(index)
                    continue
                await asyncio.sleep(2**failures)
                failures += 1
                continue
            except (ValueError, KeyError, TypeError):
                await self.fail_target(index)
                continue
            failures = 0
            if changed:
                self.rescan.set()

    async def run(self, endpoint):
        server = await asyncio.start_unix_server(self.handle, path=endpoint, limit=256)
        try:
            await self.validate_owner()
            # Verify admission without moving the cursor. Take the actual
            # observation baseline only after the subscription acknowledges.
            await self.for_targets(self.verify_target)
            self.failure = "subscription_startup_failed"
            async with (
                self.stream() as (reader, buffered),
                self.subscription_hints(reader, buffered) as (hints, reading),
            ):
                await self.subscription_baseline(reading)
                if self.stopping.is_set():
                    return
                self.failure = "listener_ready_not_persisted"
                await self.transition_ready(endpoint)
                with self.admission:
                    if reading.done():
                        reading.result()
                    if self.faulted.is_set():
                        raise LbError("Listener startup cancelled", EXIT_REFUSED)
                    os.write(1, b"ready\n")
                    self.subscription_ready = True
                with open(os.devnull, "wb") as sink:
                    os.dup2(sink.fileno(), 1)

                collectors = {
                    asyncio.create_task(self.collect(i, c))
                    for i, c in enumerate(self.collectors)
                    if i not in self.terminal and c.mode in ("poll", "wait")
                }
                pump = asyncio.create_task(self.pump(hints))
                stop = asyncio.create_task(self.stopping.wait())
                delivery = None
                self.rescan.set()
                delivery = asyncio.create_task(self.deliver())
                try:
                    deadline_at = self.holder["deadline_at"]
                    timeout = (
                        None
                        if deadline_at is None
                        else max(
                            0,
                            (
                                async_monitoring.date(deadline_at)
                                - datetime.now(timezone.utc)
                            ).total_seconds(),
                        )
                    )
                    tasks = {reading, pump, stop, delivery, *collectors}
                    done, _ = await asyncio.wait(
                        tasks, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
                    )
                    if not done:
                        await self.deadline()
                        self.rescan.set()
                        done, _ = await asyncio.wait(
                            tasks, return_when=asyncio.FIRST_COMPLETED
                        )
                    if self.stopping.is_set():
                        await self.record_failure("listener_interrupted")
                    else:
                        for worker in done & collectors:
                            worker.result()
                        if reading in done:
                            reading.result()
                        if pump in done:
                            pump.result()
                        if delivery in done:
                            self.failure = "receipt_recovery_failed"
                            delivery.result()
                except Exception as error:
                    self.revoke()
                    reason = getattr(error, "reason", self.failure)
                    await self.record_failure(reason)
                    raise
                finally:
                    for task in (pump, stop, *collectors):
                        task.cancel()
                    await asyncio.gather(
                        pump, stop, *collectors, return_exceptions=True
                    )
                    delivery.cancel()
                    await asyncio.gather(delivery, return_exceptions=True)
        finally:
            # On Python 3.13 wait_closed also waits for accepted clients.
            # The stop client must remain connected until the lock is released.
            server.close()
            for watcher in self.journal_watches.values():
                watcher.close()

    async def record_failure(self, reason):
        def fence(value, holder):
            if holder["state"] == "ready":
                mark_gap(value, self.generation)
                record_due(value, holder, datetime.now(timezone.utc))
                holder.update(state="failed", reason=reason, endpoint=None)

        await self.modify(fence, enforce_scope=False)

    async def end(self, *, failure):
        def finish(value, holder):
            if async_monitoring.subscribed_generation(value, holder) != self.generation:
                self.preserve_startup_positions(value, holder["recovery_from"])
            if holder["state"] == "stopping":
                cleanup_pending = bool(async_monitoring.stop_blockers(value))
                holder.update(
                    state="stopping" if cleanup_pending else "stopped",
                    reason="sender_cleanup_unverified"
                    if cleanup_pending
                    else "cancelled",
                    endpoint=None,
                )
            else:
                if holder["state"] != "failed":
                    if (
                        async_monitoring.subscribed_generation(value, holder)
                        == self.generation
                    ):
                        mark_gap(value, self.generation)
                    if holder["established"]:
                        record_due(value, holder, datetime.now(timezone.utc))
                    holder.update(state="failed", reason=failure, endpoint=None)

        # Only record the end of our own generation if authority changed.
        await self.modify(finish, enforce_scope=False)

    async def serve(self):
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGTERM, self.request_stop)
        loop.add_signal_handler(signal.SIGINT, self.request_stop)
        failure = "listener_interrupted"
        try:
            from logbook_cli.services import monitoring_wake

            grant = self.holder.get("wake")
            if grant:
                self.failure = "workspace_lock_unavailable"
            with monitoring_wake.workspace_lock(grant) if grant else nullcontext():
                with control_endpoint(self.doc.root) as endpoint:
                    await self.run(endpoint)
        except herdr_events.SubscriptionError as exc:
            failure = exc.reason
        except (
            OSError,
            TimeoutError,
            KeyError,
            TypeError,
            ValueError,
            LbError,
            ExceptionGroup,
        ):
            failure = self.failure
        ended = False
        try:
            await self.end(failure=failure)
            value, _ = async_monitoring.snapshot(self.doc)
            ended = value["inbox"]["state"] == "stopped"
        finally:
            try:
                fcntl.flock(self.lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(self.lock_fd)
            for connection in self.stop_connections:
                if ended:
                    connection.write(b"ok\n")
                    with suppress(OSError, TimeoutError):
                        await asyncio.wait_for(connection.drain(), 1)
                connection.close()
                with suppress(OSError, TimeoutError):
                    await asyncio.wait_for(connection.wait_closed(), 1)


def main(root, log, generation, lock_fd):
    generation, lock_fd = int(generation), int(lock_fd)
    doc = load(root, log, load_dependencies=False)
    # This is the same open lock inherited from the authorized launch, not a
    # PID or a caller-supplied claim to a listener.
    actual = os.fstat(lock_fd)
    expected = observation.scope(doc).with_suffix(".listener").lstat()
    if (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino):
        raise LbError("inbox listener lock identity mismatch", EXIT_REFUSED)
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    os.set_inheritable(lock_fd, False)
    inbox = Inbox(doc, generation, lock_fd)
    if (
        inbox.holder["state"] != "starting"
        or inbox.holder["build"] != cli_identity().implementation
    ):
        raise LbError("inbox launch state or build changed", EXIT_REFUSED)
    asyncio.run(inbox.serve())
