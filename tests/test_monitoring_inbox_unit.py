import asyncio
import select
import tempfile
import unittest
from contextlib import asynccontextmanager, contextmanager, nullcontext
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from logbook_cli import observation, unified, wait_state
from logbook_cli.adapters import herdr_events
from logbook_cli.adapters.monitoring_wake import journal_record
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services import async_monitoring, monitoring_inbox

BINDING = {
    "machine": "local",
    "server": "default",
    "pane_id": "w1:p2",
    "tab_id": "w1:t1",
    "workspace_id": "w1",
    "agent_id": "codex",
    "session_id": "native-worker",
}
OWNER = BINDING | {"pane_id": "w1:p1", "socket": "/example/herdr.sock"}
AUTHORITY = {"run_id": "run", "coordinator": None}


def state():
    target = {"binding": BINDING}
    return {
        "id": "observation",
        "revision": 1,
        "targets": [target],
        "cursors": [wait_state.initial(target)],
        "events": [],
        "answers": [],
    }


def holder(**changes):
    return {
        "owner": OWNER,
        "scope": AUTHORITY,
        "generation": 4,
        "epoch": 4,
        "revision": 1,
        "state": "ready",
        "reason": "listener_ready",
        "recovery_from": None,
        "deadline_at": None,
        "endpoint": None,
        "build": "build",
        "established": True,
    } | changes


class InboxLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.doc = SimpleNamespace(markdown_authority=True)
        self.value = state()
        self.version = "token"
        self.run = {"identity": {"run_id": "run"}, "execution": {}}
        self.context = patch.multiple(
            async_monitoring,
            load=Mock(return_value=self.doc),
            run_scope=Mock(return_value=self.run),
            cli_identity=Mock(return_value=SimpleNamespace(implementation="build")),
        )
        self.context.start()
        self.addCleanup(self.context.stop)
        for target, attr, kwargs in [
            (
                async_monitoring.observation,
                "read",
                {"side_effect": lambda doc: (self.value, self.version)},
            ),
            (async_monitoring.observation, "_change", {"side_effect": self.change}),
            (async_monitoring.observation, "listener_lock", {"side_effect": self.lock}),
            (async_monitoring.run_ownership, "require_document_coordinator", {}),
            (
                async_monitoring.run_ownership,
                "transport_fence",
                {"side_effect": lambda *args, **kw: nullcontext()},
            ),
            (async_monitoring.run_ownership, "caller", {"return_value": OWNER}),
        ]:
            p = patch.object(target, attr, **kwargs)
            p.start()
            self.addCleanup(p.stop)
        self.lock_busy = False

    def change(self, doc, token, mutate, guard=None, **options):
        if token is not None and token != self.version:
            raise LbError("version_conflict", EXIT_REFUSED)
        if guard is not None:
            guard(self.run)
        mutate(self.value)
        self.version += "-new"
        return self.value, self.version

    @contextmanager
    def lock(self, *args, **kwargs):
        if self.lock_busy:
            raise LbError(
                "listener_busy: observation already has a listener", EXIT_REFUSED
            )
        yield 7

    def run_action(self, action, **options):
        return async_monitoring.lifecycle(
            ".", "Run.md", self.version, action, **options
        )

    def test_start_records_owned_generation_before_spawn_and_is_idempotent(self):
        def worker(doc, generation, fd):
            self.assertEqual(fd, 7)
            self.assertEqual(self.value["inbox"]["state"], "starting")
            self.assertEqual(self.value["inbox"]["owner"], OWNER)
            self.assertEqual(generation, 1)
            self.value["inbox"].update(state="ready", reason="listener_ready")
            return True

        with (
            patch.object(async_monitoring, "spawn", side_effect=worker) as spawn,
            patch.object(async_monitoring, "control", return_value=True),
        ):
            result = self.run_action(
                "start", delivery="inbox", deadline_at="2090-01-01T00:00:00Z"
            )
            self.assertEqual(result.value["state"], "ready")
            self.assertEqual(result.value["notification"], "manual")
            self.assertEqual(result.value["capability"], "durable_inbox")
            repeat = self.run_action(
                "start", delivery="inbox", deadline_at="2090-01-01T00:00:00Z"
            )
            self.assertEqual(repeat.value["generation"], 1)
            spawn.assert_called_once()

    def test_resume_uses_original_epoch_and_new_generation(self):
        self.value["inbox"] = holder(state="failed")
        with patch.object(async_monitoring, "spawn", return_value=False) as spawn:
            result = self.run_action("resume")
        self.assertNotEqual(result.code, 0)
        self.assertEqual(result.value["state"], "failed")
        self.assertEqual(self.value["inbox"]["recovery_from"], 4)
        self.assertEqual(self.value["inbox"]["epoch"], 4)
        self.assertEqual(self.value["inbox"]["generation"], 5)
        spawn.assert_called_once_with(self.doc, 5, 7)
        with patch.object(async_monitoring, "spawn", return_value=False):
            self.run_action("resume")
        self.assertEqual(self.value["inbox"]["generation"], 6)
        self.assertEqual(self.value["inbox"]["recovery_from"], 4)
        self.assertEqual(self.value["last_subscribed_generation"], 4)

    def test_ready_native_inbox_with_no_pending_work_rechecks_current_gate(self):
        self.value["inbox"] = holder(
            wake={
                "channel": "orca-chat",
                "verified": True,
                "registration": {"expires_at": "2090-01-01T00:00:00Z"},
            }
        )
        with patch.object(async_monitoring, "control", return_value=True) as control:
            for action, options in (
                ("start", {"delivery": "orca-chat"}),
                ("resume", {}),
            ):
                result = self.run_action(action, **options)
                self.assertEqual(result.code, EXIT_REFUSED)
                self.assertEqual(result.value["state"], "recheck_pending")
                self.assertEqual(result.value["generation"], 4)
                self.assertEqual(result.value["version_token"], self.version)
            self.assertEqual(
                [entry.args[1] for entry in control.call_args_list],
                [b"status", b"resume"] * 2,
            )
            monitoring_inbox.append(self.value, 0, "receipt:pending", "settled")
            result = self.run_action("resume")
            self.assertEqual(result.code, EXIT_REFUSED)
            self.assertEqual(result.value["state"], "recheck_pending")
            self.assertEqual(control.call_args.args[1], b"resume")

    def test_existing_lock_refuses_start_and_stale_generation_refuses_producer(self):
        self.lock_busy = True
        with patch.object(async_monitoring, "spawn") as spawn:
            result = self.run_action("start", delivery="inbox")
        self.assertEqual(result.value["reason"], "listener_busy")
        self.assertNotIn("inbox", self.value)
        spawn.assert_not_called()
        self.value["inbox"] = holder()
        with self.assertRaisesRegex(LbError, "generation changed"):
            async_monitoring.owned(self.value, 3)

    def test_stop_fences_before_signal_and_leaves_inbox_intact(self):
        self.value["inbox"] = holder(endpoint="/example/control")
        self.lock_busy = True
        monitoring_inbox.append(self.value, 0, "receipt:key", "settled")

        def wake(owned, command):
            self.assertEqual(owned["state"], "stopping")
            self.assertEqual(command, b"stop")
            owned.update(state="stopped", reason="cancelled", endpoint=None)
            self.lock_busy = False
            return True

        with patch.object(async_monitoring, "control", side_effect=wake):
            result = self.run_action("stop")
        self.assertEqual(result.code, 0)
        self.assertEqual(result.value["unresolved_event_count"], 1)

    def test_legacy_stopping_without_marker_retains_unknown_tail(self):
        self.value["inbox"] = holder(state="stopping", generation=5, recovery_from=4)
        result = self.run_action("stop")
        self.assertEqual(result.code, 0)
        (gap,) = self.value["events"]
        self.assertEqual(gap["observation"]["event_id"], "herdr-gap:5")
        self.assertEqual(
            gap["gap_start"]["continuity"], "legacy_subscription_unverified"
        )
        self.assertTrue(async_monitoring.recovery_blockers(self.value))

    def test_stop_retains_unverified_sender_in_stopping_state(self):
        self.value["inbox"] = holder()
        self.value["events"] = [
            {
                "id": "mail-event",
                "handling": "pending",
                "notification": {"sender": {"cleanup": "creation_unverified"}},
            }
        ]
        result = self.run_action("stop")
        self.assertEqual(result.code, EXIT_REFUSED)
        self.assertEqual(result.value["state"], "stopping")
        self.assertEqual(result.value["sender_cleanup_pending"], 1)
        self.assertEqual(self.value["events"][0]["id"], "mail-event")

    def test_offline_stop_leaves_saturated_legacy_record_intact(self):
        self.value["inbox"] = holder(deadline_at="2020-01-01T00:00:00Z")
        monitoring_inbox.append(self.value, 0, "legacy", "settled")
        self.value["events"][0]["handling"] = "resolved"
        old = deepcopy(self.value["events"])
        with patch.object(observation, "EVENT_LIMIT", 1):
            result = self.run_action("stop")
        self.assertEqual(result.code, 0)
        self.assertEqual(result.value["state"], "stopped")
        self.assertEqual(result.value["saturated_exit"]["generation"], 4)
        self.assertEqual(self.value["events"], old)

        decision = {
            "exit_sha256": result.value["saturated_exit_sha256"],
            "assessment": "Original positions reviewed",
            "evidence": ["operation-receipt"],
        }
        authority = AUTHORITY | {"coordinator": {"term": 2}}
        with (
            patch.object(async_monitoring, "scope", return_value=authority),
            patch.object(
                async_monitoring.run_ownership, "require_coordinator"
            ) as signed,
            patch(
                "logbook_cli.services.agent_observation._input", return_value=decision
            ),
        ):
            reconcile = async_monitoring.reconcile_capacity
            with self.assertRaisesRegex(LbError, "version_conflict"):
                reconcile(".", "Run.md", 4, "decision", "stale")
            with self.assertRaisesRegex(LbError, "match the original compact gap"):
                reconcile(".", "Run.md", 3, "decision", self.version)
            recovered = reconcile(".", "Run.md", 4, "decision", self.version)
            self.assertEqual(recovered.value["reason"], "legacy_capacity_reconciled")
            checkpoint = deepcopy(self.value["saturated_exit_reconciliation"])
            reconcile(".", "Run.md", 4, "decision", self.version)
            self.assertEqual(self.value["saturated_exit_reconciliation"], checkpoint)
            self.assertEqual(
                self.value["saturated_exit"], result.value["saturated_exit"]
            )
            self.assertEqual(self.value["events"], old)
            self.assertFalse(observation.compact_gap_pending(self.value))
            signed.assert_called_with(self.run)

        with patch.object(observation, "EVENT_LIMIT", 1):
            observation.admit(self.value, new_work=False, terminal=True)
            with self.assertRaisesRegex(LbError, "capacity_exceeded"):
                observation.admit(self.value, new_work=True)

    def test_stop_after_process_loss_marks_gap_and_never_signals_by_pid(self):
        self.value["inbox"] = holder()
        with patch.object(async_monitoring, "control") as wake:
            result = self.run_action("stop")
        self.assertEqual(result.code, 0)
        self.assertEqual(result.value["state"], "stopped")
        self.assertEqual(
            self.value["events"][0]["observation"]["kind"], "observation_gap"
        )
        wake.assert_not_called()

    def test_changed_authority_refuses_resume_without_spawn(self):
        self.value["inbox"] = holder(state="failed", scope={"run_id": "other"})
        with patch.object(async_monitoring, "spawn") as spawn:
            result = self.run_action("resume")
        self.assertEqual(result.value["reason"], "coordinator_changed")
        spawn.assert_not_called()

    def test_receipt_commits_before_signal_then_replay_preserves_handling(self):
        self.value["inbox"] = holder()
        payload = {
            "operation_id": "original-operation",
            "receipt_id": "result-one",
            "occurred_at": "2020-01-01T00:00:00Z",
            "kind": "completed",
        }

        def wake(owner, command, timeout):
            self.assertEqual(
                command, b"receipt " + self.value["events"][0]["id"].encode()
            )
            return False

        with (
            patch.object(monitoring_inbox, "load", return_value=self.doc),
            patch.object(
                monitoring_inbox,
                "cli_identity",
                return_value=SimpleNamespace(implementation="build"),
            ),
            patch.object(
                monitoring_inbox.agent_observation, "_input", return_value=payload
            ),
            patch.object(
                monitoring_inbox,
                "producer_binding",
                return_value=(0, BINDING, OWNER["socket"]),
            ),
            patch.object(
                monitoring_inbox, "operation_attribution", return_value="confirmed"
            ) as operation,
            patch.object(async_monitoring, "control", side_effect=wake) as control,
        ):
            result = monitoring_inbox.receipt(
                ".", "Run.md", "receipt.json", self.version, 4
            )
            self.assertFalse(result["listener_notified"])
            self.assertEqual(self.value["cursors"][0]["sequence"], 1)
            retry = monitoring_inbox.receipt(
                ".", "Run.md", "receipt.json", self.version, 4
            )
            self.assertTrue(retry["replay"])
            self.assertEqual(retry["event_id"], result["event_id"])
            self.assertEqual(self.value["cursors"][0]["sequence"], 1)
            self.value["events"][0]["handling"] = "resolved"
            replay = monitoring_inbox.receipt(
                ".", "Run.md", "receipt.json", self.version, 4
            )
            self.assertTrue(replay["replay"])
            self.assertEqual(replay["event_id"], result["event_id"])
            self.assertEqual(self.value["events"][0]["handling"], "resolved")
            self.assertEqual(control.call_count, 2)
            self.assertEqual(operation.call_count, 6)


class InboxEventTests(unittest.TestCase):
    def test_later_compact_exit_archives_prior_deadline_only_record(self):
        value = state() | {
            "inbox": holder(generation=5, epoch=5, deadline_at="2020-01-01T00:00:00Z"),
            "saturated_exit": {
                "generation": 4,
                "gap": False,
                "due_at": "2019-01-01T00:00:00Z",
            },
        }
        original = deepcopy(value["saturated_exit"])
        monitoring_inbox.append(value, 0, "legacy", "settled")
        value["events"][0]["handling"] = "resolved"
        with patch.object(observation, "EVENT_LIMIT", 1):
            monitoring_inbox.finish_lifecycle(
                value, value["inbox"], gap=True, state="stopped", reason="cancelled"
            )
            observation.admit(value, new_work=False, terminal=True)
        self.assertEqual(value["saturated_exit_history"], [{"exit": original}])
        self.assertEqual(value["saturated_exit"]["generation"], 5)
        self.assertTrue(observation.compact_gap_pending(value))

    def test_legacy_full_generation_can_leave_bounded_exit_evidence(self):
        value = state()
        value["inbox"] = holder(deadline_at="2020-01-01T00:00:00Z")
        monitoring_inbox.append(value, 0, "legacy", "settled")
        value["events"][0]["handling"] = "resolved"
        before = deepcopy(value["events"])
        with patch.object(observation, "EVENT_LIMIT", 1):
            monitoring_inbox.finish_lifecycle(
                value, value["inbox"], gap=True, state="stopped", reason="cancelled"
            )
            observation.admit(value, new_work=False, terminal=True)
        self.assertEqual(value["events"], before)
        self.assertEqual(value["inbox"]["state"], "stopped")
        self.assertEqual(value["saturated_exit"]["generation"], 4)
        self.assertTrue(value["saturated_exit"]["gap"])

    def test_three_targets_reserve_gap_and_deadline_even_at_event_limit(self):
        value = state() | {"inbox": holder(deadline_at="2020-01-01T00:00:00Z")}
        for n in (3, 4):
            target = {"binding": BINDING | {"pane_id": f"w1:p{n}"}}
            value["targets"].append(target)
            value["cursors"].append(wait_state.initial(target))
        monitoring_inbox.append(value, 0, "receipt", "settled")
        value["events"][0]["handling"] = "resolved"
        with patch.object(observation, "EVENT_LIMIT", 7):
            observation.admit(value, new_work=False)
            full = deepcopy(value)
            monitoring_inbox.append(full, 0, "another", "settled")
            with self.assertRaisesRegex(LbError, "capacity_exceeded"):
                observation.admit(full, new_work=False)
            monitoring_inbox.mark_gap(value, 4)
            monitoring_inbox.record_due(
                value, value["inbox"], datetime.now(timezone.utc)
            )
            value["inbox"]["state"] = "stopped"
            observation.admit(value, new_work=False)
        self.assertEqual(len(value["events"]), 7)

    def test_retired_cursor_migration_preserves_newer_position(self):
        value = state()
        cursor = value["cursors"].pop()
        cursor["native_position"] = {"terminal_id": "old", "state_change_seq": 4}
        cursor["native_completion"] = {"terminal_id": "old", "state_change_seq": 3}
        value["retired"] = {
            "past": {"target": value["targets"].pop(), "context": cursor}
        }
        latest = {"terminal_id": "newer", "state_change_seq": 9}
        observation.save_source_position(value, BINDING, native_position=latest)
        observation.normalize_source_positions(value)
        self.assertEqual(set(cursor) & {"native_position", "native_completion"}, set())
        self.assertEqual(
            observation.source_position(value, BINDING)["native_position"], latest
        )
        self.assertEqual(
            observation.source_position(value, BINDING)["native_completion"][
                "state_change_seq"
            ],
            3,
        )

    def test_deadline_and_gap_are_once_per_epoch_across_resume(self):
        value = state()
        record = holder(deadline_at="2020-01-01T00:00:00Z")
        instant = datetime.now(timezone.utc)
        monitoring_inbox.record_due(value, record, instant)
        monitoring_inbox.mark_gap(value, 4)
        monitoring_inbox.record_due(value, record | {"generation": 5}, instant)
        monitoring_inbox.mark_gap(value, 4)
        self.assertEqual(
            [e["observation"]["kind"] for e in value["events"]],
            ["deadline", "observation_gap"],
        )
        self.assertEqual(value["cursors"][0]["sequence"], 2)

    def test_question_revision_is_distinct_without_native_answer_authority(self):
        first = {
            "operation_id": "op",
            "receipt_id": "first",
            "kind": "needs_input",
            "question_id": "question",
            "revision": "1",
            "occurred_at": "2020-01-01T00:00:00Z",
        }
        first_key = monitoring_inbox.receipt_fields(first)
        self.assertEqual(
            first_key, monitoring_inbox.receipt_fields(first | {"receipt_id": "again"})
        )
        self.assertNotEqual(
            first_key, monitoring_inbox.receipt_fields(first | {"revision": "2"})
        )
        with self.assertRaisesRegex(LbError, "invalid monitoring receipt fields"):
            monitoring_inbox.receipt_fields(first | {"body": "private"})

    def test_unknown_or_foreign_operation_is_refused(self):
        run = {"execution": {"tasks": {}, "operations": {"op": {"outcome": "unknown"}}}}
        with self.assertRaisesRegex(LbError, "submitted original operation"):
            monitoring_inbox.require_operation(run, BINDING, "op")

    def test_conflicting_replay_leaves_cursor_and_event_unchanged(self):
        value = state()
        monitoring_inbox.append(value, 0, "receipt:key", "settled")
        before = deepcopy(value)
        with self.assertRaisesRegex(LbError, "conflicting observation event"):
            monitoring_inbox.append(value, 0, "receipt:key", "blocked")
        self.assertEqual(value, before)


class HerdrSubscriptionTests(unittest.IsolatedAsyncioTestCase):
    async def test_subscribe_buffers_hints_until_ack(self):
        conn = asyncio.StreamReader()
        conn.feed_data(
            b'{"event":"pane.agent_status_changed","data":{"pane_id":"w1:p2"}}\n'
            b'{"id":"lb-monitoring","result":{"type":"subscription_started"}}\n'
        )
        writer = Mock(drain=AsyncMock(), wait_closed=AsyncMock())
        with patch.object(asyncio, "open_unix_connection", return_value=(conn, writer)):
            async with herdr_events.subscribe("/example/socket", {"w1:p2": 0}) as (
                _,
                hints,
            ):
                self.assertEqual(hints, ["w1:p2"])
        self.assertIn(b'"method": "events.subscribe"', writer.write.call_args.args[0])
        writer.close.assert_called_once()

    async def test_disconnect_and_wrong_target_are_distinct_from_completion(self):
        conn = asyncio.StreamReader()
        conn.feed_eof()
        with self.assertRaisesRegex(LbError, "subscription_lost"):
            await herdr_events.frame(conn)
        with self.assertRaisesRegex(LbError, "subscription_unexpected_pane"):
            herdr_events.pane_hint(
                {"event": "pane.agent_status_changed", "data": {"pane_id": "wrong"}},
                {"w1:p2"},
            )

    async def test_worker_subscribes_before_baseline_then_blocks_without_sampling(self):
        value = state() | {"inbox": holder(state="starting")}
        reader = asyncio.StreamReader()
        phases = []

        @asynccontextmanager
        async def subscribe(*args, **options):
            phases.append("subscribe")
            yield reader, []

        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
        inbox.validate_owner = AsyncMock()
        inbox.verify_target = AsyncMock(
            side_effect=lambda index: phases.append("verify")
        )
        inbox.sample = AsyncMock(side_effect=lambda *a, **k: phases.append("baseline"))
        is_ready = asyncio.Event()

        async def ready(endpoint):
            phases.append("ready")
            is_ready.set()

        inbox.transition_ready = AsyncMock(side_effect=ready)
        inbox.record_failure = AsyncMock()
        server = Mock(wait_closed=AsyncMock())
        with (
            patch.object(asyncio, "start_unix_server", return_value=server),
            patch.object(herdr_events, "subscribe", subscribe),
            patch.object(monitoring_inbox.os, "write") as ready,
            patch.object(monitoring_inbox.os, "dup2"),
        ):
            task = asyncio.create_task(inbox.run("/example/socket"))
            await asyncio.wait_for(is_ready.wait(), 1)
            self.assertFalse(task.done())
            self.assertEqual(phases, ["verify", "subscribe", "baseline", "ready"])
            ready.assert_called_once_with(1, b"ready\n")
            inbox.request_stop()
            await task
        inbox.sample.assert_awaited_once_with(0, initializing=True)

    async def test_eof_after_ack_before_baseline_prevents_ready(self):
        value = state() | {"inbox": holder(state="starting")}
        reader = asyncio.StreamReader()
        sampled = asyncio.Event()
        release = asyncio.Event()

        @asynccontextmanager
        async def subscribe(*args, **options):
            yield reader, []

        async def sample(*args, **kwargs):
            sampled.set()
            await release.wait()

        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
        inbox.validate_owner = AsyncMock()
        inbox.verify_target = AsyncMock()
        inbox.sample = AsyncMock(side_effect=sample)
        inbox.transition_ready = AsyncMock()
        inbox.record_failure = AsyncMock()
        with (
            patch.object(asyncio, "start_unix_server", return_value=Mock()),
            patch.object(herdr_events, "subscribe", subscribe),
            patch.object(monitoring_inbox.os, "write") as write,
            patch.object(monitoring_inbox.os, "dup2"),
        ):
            task = asyncio.create_task(inbox.run("/example/socket"))
            await asyncio.wait_for(sampled.wait(), 1)
            reader.feed_eof()
            release.set()
            with self.assertRaisesRegex(
                herdr_events.SubscriptionError, "subscription_lost"
            ):
                await asyncio.wait_for(task, 1)
            write.assert_not_called()
        inbox.transition_ready.assert_not_awaited()

    async def test_post_ack_hints_follow_buffered_hints_and_remain_bounded(self):
        value = state() | {"inbox": holder(state="starting")}
        reader = asyncio.StreamReader()
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
        async with inbox.subscription_hints(reader, [OWNER["pane_id"]]) as (
            hints,
            reading,
        ):
            reader.feed_data(
                b'{"event":"pane.agent_status_changed","data":{"pane_id":"w1:p2"}}\n'
            )
            self.assertEqual(await hints.get(), OWNER["pane_id"])
            self.assertEqual(await asyncio.wait_for(hints.get(), 1), BINDING["pane_id"])
            self.assertEqual(
                inbox.measurements()["counters"]["subscription_startup_frames"], 1
            )
            line = b'{"event":"pane.agent_status_changed","data":{"pane_id":"w1:p2"}}\n'
            reader.feed_data(line * (hints.maxsize + 1))
            with self.assertRaisesRegex(
                herdr_events.SubscriptionError, "subscription_hint_overflow"
            ):
                await asyncio.wait_for(reading, 1)
            self.assertTrue(inbox.faulted.is_set())


class HerdrAckErrorTests(unittest.IsolatedAsyncioTestCase):
    async def test_protocol_22_distinguishes_request_rejection_mismatch_and_bad_ack(
        self,
    ):
        for line, reason in (
            (
                b'{"id":"lb-monitoring","error":{"code":"invalid_argument","message":"private"}}\n',
                "subscription_rejected",
            ),
            (
                b'{"id":"another","result":{"type":"subscription_started"}}\n',
                "subscription_ack_mismatch",
            ),
            (
                b'{"id":"lb-monitoring","result":{"type":"pane"}}\n',
                "subscription_invalid_ack",
            ),
        ):
            with self.subTest(reason=reason):
                stream = asyncio.StreamReader()
                stream.feed_data(line)
                with self.assertRaises(herdr_events.SubscriptionError) as raised:
                    await herdr_events.acknowledge(stream, "lb-monitoring", {"w1:p2"})
                self.assertEqual(raised.exception.reason, reason)
                self.assertNotIn("private", str(raised.exception))


class ReviewRecoveryTests(unittest.TestCase):
    def test_early_and_late_receipts_use_immutable_operation_binding(self):
        from logbook_cli import unified

        original = {"id": "previous-binding", "session_id": BINDING["session_id"]}
        execution = {
            "monitoring_dispatches": {
                unified.digest(BINDING): {"operation_id": "later"}
            },
            "tasks": {
                "task": {
                    "current_binding_id": "changed-binding",
                    "execution_bindings": {"previous-binding": original},
                }
            },
            "operations": {
                "early": {
                    "provenance": "adapter",
                    "outcome": "unknown",
                    "request": {
                        "run_id": "run",
                        "task_id": "task",
                        "binding_id": "previous-binding",
                        "binding_digest": unified.digest(original),
                        "session_id": BINDING["session_id"],
                    },
                }
            },
        }
        run = {"identity": {"run_id": "run"}, "execution": execution}
        value = state()
        with patch.object(monitoring_inbox, "native_binding", return_value=BINDING):
            self.assertEqual(
                monitoring_inbox.operation_attribution(run, BINDING, "early"), "pending"
            )
            for receipt in ("same-state-1", "same-state-2"):
                monitoring_inbox.append(
                    value,
                    0,
                    receipt,
                    "blocked",
                    source="bound_receipt",
                    operation_id="early",
                )
                value["events"][-1]["attribution"] = "pending"
            execution["operations"]["early"]["outcome"] = "submitted"
            monitoring_inbox.refresh_receipts(value, run)
            monitoring_inbox.require_operation(run, BINDING, "early")
            self.assertEqual(
                [event["attribution"] for event in value["events"]], ["confirmed"] * 2
            )
            self.assertEqual(value["cursors"][0]["sequence"], 2)
            with self.assertRaises(LbError):
                monitoring_inbox.require_operation(
                    run, BINDING | {"pane_id": "foreign"}, "early"
                )

    def test_armed_and_recovery_are_distinct_from_listening(self):
        value = state() | {"inbox": holder(wake={"channel": "orca-mail"})}
        armed = async_monitoring.report(value, "current").value
        self.assertEqual(
            (armed["state"], armed["inbox_state"], armed["channel_state"]),
            ("armed", "ready", "armed"),
        )
        monitoring_inbox.mark_gap(value, 4)
        blocked = async_monitoring.report(value, "current", require_ready=True)
        self.assertEqual(blocked.code, EXIT_REFUSED)
        self.assertEqual(blocked.value["state"], "recovery_required")
        self.assertEqual(
            blocked.value["recovery_event_ids"], [value["events"][0]["id"]]
        )
        value["events"][0]["handling"] = "resolved"
        self.assertEqual(
            async_monitoring.report(value, "current").value["state"], "armed"
        )

    def test_unknown_and_expired_channels_do_not_report_success(self):
        value = state() | {
            "inbox": holder(
                wake={
                    "channel": "orca-mail",
                    "registration": {"expires_at": "2020-01-01T00:00:00Z"},
                    "verified": True,
                }
            )
        }
        result = async_monitoring.report(value, "token", require_ready=True)
        self.assertEqual(result.code, EXIT_REFUSED)
        self.assertEqual(result.value["inbox_state"], "ready")
        self.assertEqual(result.value["notification_blocked"], "native_lease_expired")
        value["events"] = [
            {"id": "read", "handling": "pending", "notification": {"state": "read"}}
        ]
        result = async_monitoring.report(value, "token", require_ready=True)
        self.assertEqual(result.value["state"], "recovery_required")
        self.assertEqual(result.value["recovery_event_ids"], ["read"])

    def test_refresh_repairs_old_disputed_and_absence_does_not_mark_it_terminal(self):
        value = state()
        monitoring_inbox.append(
            value,
            0,
            "receipt:early",
            "blocked",
            operation_id="op",
            source="bound_receipt",
        )
        value["events"][0]["attribution"] = "disputed"
        monitoring_inbox.refresh_receipts(value, {"execution": {}})
        self.assertEqual(value["events"][0]["attribution"], "pending")
        with patch.object(
            monitoring_inbox, "operation_attribution", return_value="confirmed"
        ):
            monitoring_inbox.refresh_receipts(value, {})
        self.assertEqual(value["events"][0]["attribution"], "confirmed")
        self.assertEqual(value["cursors"][0]["sequence"], 1)

    def test_stop_refuses_during_transport_without_saving_revocation(self):
        value = state() | {"inbox": holder()}
        with (
            patch.object(
                async_monitoring.run_ownership,
                "transport_fence",
                side_effect=async_monitoring.run_ownership.TransportInFlight(),
            ),
            patch.object(async_monitoring, "snapshot", return_value=(value, "current")),
            patch.object(async_monitoring.observation, "_change") as change,
        ):
            result = async_monitoring.stop(Mock(), value, "current", AUTHORITY)
        self.assertEqual(result.code, EXIT_REFUSED)
        self.assertEqual(result.value["reason"], "transport_in_flight")
        change.assert_not_called()

    def test_transfer_gate_keeps_history_but_requires_a_verified_stop(self):
        require = async_monitoring.run_ownership.require_stopped_inbox
        for state_name in ("starting", "ready", "stopping", "failed"):
            monitoring = {"inbox": {"state": state_name}, "events": [{"id": "pending"}]}
            with (
                self.subTest(state=state_name),
                self.assertRaisesRegex(LbError, "Stop the asynchronous inbox"),
            ):
                require({"monitoring": monitoring})
        require(
            {
                "monitoring": {
                    "inbox": {"state": "stopped"},
                    "events": [{"id": "pending"}],
                }
            }
        )


class InboxSourcePositionTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_recovery_does_not_create_a_second_outage(self):
        value = state() | {"inbox": holder(), "last_subscribed_generation": 4}

        def worker(generation):
            with patch.object(
                async_monitoring, "snapshot", return_value=(value, "token")
            ):
                inbox = monitoring_inbox.Inbox(Mock(), generation, 7)

            async def modify(update, **kwargs):
                update(value, value["inbox"])

            inbox.modify = modify
            return inbox

        await worker(4).record_failure("subscription_lost")
        value["inbox"] = holder(generation=5, recovery_from=4, state="starting")
        await worker(5).end(failure="subscription_startup_failed")
        value["inbox"] = holder(generation=6, recovery_from=4, state="starting")
        recovered = worker(6)
        position = {"terminal_id": "target", "state_change_seq": 10}
        recovered.start_positions[unified.digest(BINDING)] = {
            "at": "2040-01-01T00:00:00+00:00",
            "position": position,
        }
        recovered.start_samples[0] = {"binding": BINDING, "state": "idle", **position}
        await recovered.transition_ready("control")
        self.assertEqual(
            [row["observation"]["event_id"] for row in value["events"]], ["herdr-gap:4"]
        )
        self.assertEqual(value["events"][0]["gap_end"]["position"], position)
        self.assertTrue(async_monitoring.recovery_blockers(value))
        observation.event_transition(
            value,
            value["events"][0]["id"],
            "checked-outage",
            "resolve",
            {
                "assessment": "Original bounded outage reconciled",
                "evidence": ["source-receipt"],
            },
        )
        self.assertEqual(async_monitoring.recovery_blockers(value), [])

    async def test_failed_partial_baseline_does_not_advance_position_or_add_gap(self):
        value = state() | {
            "inbox": holder(state="starting", generation=5, recovery_from=4),
            "last_subscribed_generation": 4,
        }
        other = {"binding": BINDING | {"pane_id": "w1:p3"}}
        value["targets"].append(other)
        value["cursors"].append(wait_state.initial(other))
        original = {"terminal_id": "old", "state_change_seq": 10}
        observation.save_source_position(value, BINDING, native_position=original)
        monitoring_inbox.mark_gap(value, 4)
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 5, 7)

        async def modify(update, **kwargs):
            update(value, value["inbox"])

        inbox.modify = modify
        inbox.target_observation = AsyncMock(
            side_effect=[
                {
                    "binding": BINDING,
                    "state": "idle",
                    "terminal_id": "old",
                    "state_change_seq": 2,
                },
                LbError("Other target failed initial verification", EXIT_REFUSED),
            ]
        )
        await inbox.sample(0, initializing=True)
        with self.assertRaisesRegex(LbError, "Other target"):
            await inbox.sample(1, initializing=True)
        await inbox.end(failure="target_identity_unverified")
        self.assertEqual(
            observation.source_position(value, BINDING)["native_position"], original
        )
        self.assertEqual(
            [e["observation"]["event_id"] for e in value["events"]], ["herdr-gap:4"] * 2
        )
        self.assertEqual(
            value["events"][0]["startup_position_change"]["after"]["state_change_seq"],
            2,
        )
        receipt_id, _ = monitoring_inbox.append(value, 0, "receipt:original", "settled")
        original_receipt = deepcopy(value["events"][-1])
        value["inbox"] = holder(state="starting", generation=6, recovery_from=4)
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            recovered = monitoring_inbox.Inbox(Mock(), 6, 7)
        recovered.modify = modify
        recovered.target_observation = AsyncMock(
            side_effect=[
                {
                    "binding": BINDING,
                    "state": "idle",
                    "terminal_id": "old",
                    "state_change_seq": 3,
                },
                {"binding": other["binding"], "state": "idle"},
            ]
        )
        await recovered.sample(0, initializing=True)
        await recovered.sample(1, initializing=True)
        await recovered.transition_ready("control")
        gaps = async_monitoring.recovery_blockers(value)
        self.assertEqual(len(gaps), 2)
        self.assertEqual(gaps[0]["gap_end"]["position"]["state_change_seq"], 3)
        self.assertEqual(
            gaps[0]["startup_position_change"]["after"]["state_change_seq"], 2
        )
        for gap in gaps:
            observation.event_transition(
                value,
                gap["id"],
                "reconciled-outage",
                "resolve",
                {"assessment": "Verified original positions", "evidence": [receipt_id]},
            )
        self.assertEqual(async_monitoring.recovery_blockers(value), [])
        self.assertEqual(value["events"][-1], original_receipt)

    async def test_cancelled_worker_cannot_persist_readiness(self):
        value = state() | {"inbox": holder(state="starting")}
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)

        async def modify(update):
            inbox.request_stop()
            update(value, value["inbox"])

        inbox.modify = modify
        with self.assertRaisesRegex(LbError, "startup cancelled"):
            await inbox.transition_ready("control")
        self.assertEqual(value["inbox"]["state"], "starting")

    @unittest.skipUnless(
        hasattr(select, "kqueue"), "requires Darwin vnode notifications"
    )
    async def test_exact_journal_write_rechecks_without_a_timer(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "journal"
            path.write_text("")
            grant = {
                "registration": {
                    "id": "lease",
                    "native_journal": journal_record(path, "uuid", directory),
                }
            }
            value = state() | {"inbox": holder(wake=grant)}
            with patch.object(
                async_monitoring, "snapshot", return_value=(value, "token")
            ):
                inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
                inbox.watch_native_turns()
                try:
                    self.assertFalse(inbox.rescan.is_set())
                    path.write_text("native turn ended\n")
                    await asyncio.wait_for(inbox.rescan.wait(), 1)
                    self.assertTrue(inbox.recheck)
                finally:
                    for watcher in inbox.journal_watches.values():
                        watcher.close()

    async def test_reconnect_without_fresh_position_does_not_reuse_old_position(self):
        value = state() | {"inbox": holder(state="starting", recovery_from=3)}
        observation.save_source_position(
            value,
            BINDING,
            native_position={"terminal_id": "old", "state_change_seq": 4},
        )
        monitoring_inbox.mark_gap(value, 3)
        monitoring_inbox.mark_gap(value, 2)
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)

        async def modify(update):
            update(value, value["inbox"])

        inbox.modify = modify
        inbox.target_observation = AsyncMock(
            return_value={"binding": BINDING, "state": "idle"}
        )
        await inbox.sample(0, initializing=True)
        await inbox.transition_ready("control")
        gap = value["events"][0]
        self.assertEqual(gap["gap_start"]["position"]["state_change_seq"], 4)
        self.assertIsNone(gap["gap_end"]["position"])
        self.assertNotIn("gap_end", value["events"][1])

    async def test_repeated_backward_position_creates_independent_gap(self):
        value = state() | {"inbox": holder()}
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)

        async def modify(update):
            update(value, value["inbox"])

        inbox.modify = modify
        inbox.target_observation = AsyncMock(
            side_effect=[
                {
                    "binding": BINDING,
                    "state": "idle",
                    "terminal_id": "original",
                    "state_change_seq": seq,
                }
                for seq in (20, 10, 10, 20, 10)
            ]
        )
        for _ in range(3):
            await inbox.sample(0)
        self.assertEqual(len(value["events"]), 1)
        value["events"][0]["handling"] = "resolved"
        for _ in range(2):
            await inbox.sample(0)
        self.assertEqual(
            [row["handling"] for row in value["events"]], ["resolved", "pending"]
        )

    async def test_same_state_positions_are_saved_without_manufacturing_results(self):
        value = state() | {"inbox": holder()}
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)

        async def modify(update):
            update(value, value["inbox"])

        inbox.modify = modify
        items = [
            {
                "binding": BINDING,
                "terminal_id": "original",
                "state": "idle",
                "state_change_seq": seq,
                "completion_seq": seq,
            }
            for seq in (2, 4, 1)
        ]
        inbox.target_observation = AsyncMock(side_effect=items)
        await inbox.sample(0)
        await inbox.sample(0)
        self.assertEqual(
            observation.source_position(value, BINDING)["native_completion"][
                "state_change_seq"
            ],
            4,
        )
        self.assertNotIn("native_completion", value["cursors"][0])
        self.assertEqual(value["events"], [])
        await inbox.sample(0)
        self.assertEqual(value["events"][0]["observation"]["kind"], "observation_gap")
        self.assertEqual(value["cursors"][0]["sequence"], 1)


class InboxStopSocketTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_measurement_does_not_trigger_work(self):
        value = state() | {"inbox": holder()}
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
            stream = asyncio.StreamReader()
            stream.feed_data(b"measure\n")
            writer = Mock(drain=AsyncMock())
            before = inbox.measurements()
            await inbox.handle(stream, writer)
            self.assertFalse(inbox.rescan.is_set())
            inbox.count("subscription_live_frames")
            after = inbox.measurements()
        self.assertEqual(before["counters"]["subscription_live_frames"], 0)
        self.assertEqual(after["counters"]["subscription_live_frames"], 1)
        self.assertEqual(after["counters"]["event_observations"], 0)
        self.assertFalse(after["periodic_sampling"])
        self.assertNotIn(b"native-worker", writer.write.call_args.args[0])

    async def test_revoked_worker_refuses_control_before_failure_is_persisted(self):
        value = state() | {"inbox": holder()}
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
            inbox.revoke()
            for request in (b"status", b"resume", b"measure", b"rescan"):
                reader = asyncio.StreamReader()
                reader.feed_data(request + b"\n")
                writer = Mock(drain=AsyncMock())
                await inbox.handle(reader, writer)
                writer.write.assert_not_called()
            self.assertFalse(inbox.rescan.is_set())

    async def test_stop_connection_does_not_prevent_socket_shutdown(self):
        import tempfile
        from pathlib import Path

        value = state() | {"inbox": holder(state="starting")}
        ready = asyncio.Event()

        @asynccontextmanager
        async def subscribe(*args, **options):
            yield asyncio.StreamReader(), []

        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
        inbox.validate_owner = AsyncMock()
        inbox.verify_target = AsyncMock()
        inbox.sample = AsyncMock()

        async def delivery():
            await asyncio.Event().wait()

        async def transition(endpoint):
            value["inbox"]["state"] = "stopping"
            ready.set()

        inbox.deliver = delivery
        inbox.transition_ready = transition
        inbox.end = AsyncMock(
            side_effect=lambda **options: value["inbox"].update(state="stopped")
        )
        import fcntl
        import os

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(async_monitoring, "snapshot", return_value=(value, "token")),
            patch.object(herdr_events, "subscribe", subscribe),
            patch.object(monitoring_inbox.os, "write"),
            patch.object(monitoring_inbox.os, "dup2"),
        ):
            lock = Path(directory) / "listener"
            inbox.lock_fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
            fcntl.flock(inbox.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            check_fd = os.open(lock, os.O_RDWR)
            endpoint = Path(directory) / "control"
            run = inbox.run
            inbox.run = lambda ignored_endpoint: run(endpoint)
            worker = asyncio.create_task(inbox.serve())
            try:
                await asyncio.wait_for(ready.wait(), 1)
                client, peer = await asyncio.open_unix_connection(endpoint)
                try:
                    peer.write(b"stop\n")
                    await peer.drain()
                    self.assertEqual(
                        await asyncio.wait_for(client.readline(), 0.5), b"ok\n"
                    )
                    fcntl.flock(check_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    await asyncio.wait_for(asyncio.shield(worker), 0.5)
                finally:
                    peer.close()
                    await peer.wait_closed()
            finally:
                for writer in inbox.stop_connections:
                    writer.close()
                if not worker.done():
                    worker.cancel()
                    await asyncio.gather(worker, return_exceptions=True)
                os.close(check_fd)
