import asyncio
import unittest
from contextlib import asynccontextmanager, contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from logbook_cli import wait_state
from logbook_cli.adapters import herdr_events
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
            return True

        with patch.object(async_monitoring, "control", side_effect=wake):
            result = self.run_action("stop")
        self.assertEqual(result.code, 0)
        self.assertEqual(result.value["unresolved_event_count"], 1)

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
            patch.object(monitoring_inbox, "require_operation") as operation,
            patch.object(async_monitoring, "control", side_effect=wake) as control,
        ):
            result = monitoring_inbox.receipt(
                ".", "Run.md", "receipt.json", self.version, 4
            )
            self.assertFalse(result["listener_notified"])
            self.assertEqual(self.value["cursors"][0]["sequence"], 1)
            self.value["events"][0]["handling"] = "resolved"
            replay = monitoring_inbox.receipt(
                ".", "Run.md", "receipt.json", self.version, 4
            )
            self.assertTrue(replay["replay"])
            self.assertEqual(replay["event_id"], result["event_id"])
            self.assertEqual(self.value["events"][0]["handling"], "resolved")
            control.assert_called_once()
            self.assertEqual(operation.call_count, 4)


class InboxEventTests(unittest.TestCase):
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
        async def subscribe(*args):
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
            inbox.stopping.set()
            await task
        inbox.sample.assert_awaited_once_with(0, initializing=True)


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
