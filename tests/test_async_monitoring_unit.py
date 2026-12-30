import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from click.testing import CliRunner

from logbook_cli import observation
from logbook_cli.commands.agent_monitoring import monitoring
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services import async_monitoring


class AsyncMonitoringTests(unittest.TestCase):
    def setUp(self):
        self.doc = SimpleNamespace(markdown_authority=True)
        self.value = {
            "targets": [{"binding": {"pane_id": "example-pane"}}],
            "events": [{"handling": "pending"}, {"handling": "resolved"}],
            "answers": [{"status": "unknown"}],
            "listener": {"status": "active", "generation": 4},
        }
        self.before = deepcopy(self.value)
        self.addCleanup(patch.stopall)
        patch.object(async_monitoring, "load", return_value=self.doc).start()
        self.read = patch.object(observation, "read", return_value=(self.value, "current")).start()
        self.authority = patch.object(
            async_monitoring.run_ownership, "require_document_coordinator"
        ).start()
        self.change = patch.object(observation, "_change").start()
        self.lock = patch.object(observation, "listener_lock").start()

    def tearDown(self):
        self.change.assert_not_called()
        self.lock.assert_not_called()
        self.assertEqual(self.value, self.before)

    def run_command(self, *args):
        return CliRunner().invoke(monitoring, list(args))

    def test_status_is_read_only_and_saved_foreground_marker_is_not_async_liveness(self):
        result = self.run_command("status", "Run.md", "--json")
        self.assertEqual(result.exit_code, 0, result.output)
        value = json.loads(result.output)
        self.assertEqual(value["state"], "stopped")
        self.assertIsNone(value["generation"])
        self.assertTrue(value["foreground_listener_recorded"])
        self.assertEqual(value["unresolved_event_count"], 1)
        self.assertEqual(value["pending_answer_count"], 1)
        self.authority.assert_not_called()

    def test_start_refuses_unverified_gate_and_resume_cannot_enable(self):
        for action, reason in (("start", "capability_unavailable"), ("resume", "not_started")):
            with self.subTest(action=action):
                result = self.run_command(action, "Run.md", "--expect-version", "current", "--json")
                self.assertEqual(result.exit_code, EXIT_REFUSED, result.output)
                self.assertEqual(json.loads(result.output)["reason"], reason)

    def test_stop_is_idempotent_and_requires_the_current_token(self):
        for _ in range(2):
            result = self.run_command("stop", "Run.md", "--expect-version", "current", "--json")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(json.loads(result.output)["reason"], "already_stopped")
        refusal = self.run_command("stop", "Run.md", "--expect-version", "stale", "--json")
        self.assertEqual(refusal.exit_code, EXIT_REFUSED, refusal.output)
        self.assertEqual(json.loads(refusal.output)["reason"], "version_conflict")
        self.assertEqual(self.authority.call_count, 2)

    def test_rereads_after_native_authority_check(self):
        self.read.side_effect = [(self.value, "current"), (self.value, "changed")]
        result = async_monitoring.lifecycle(".", "Run.md", "current", "stop")
        self.assertEqual(result.code, EXIT_REFUSED)
        self.assertEqual(result.value["reason"], "version_conflict")

    def test_missing_token_is_usage_error(self):
        for action in ("start", "resume", "stop"):
            with self.subTest(action=action):
                self.assertEqual(self.run_command(action, "Run.md").exit_code, 2)
        self.read.assert_not_called()

    def test_start_requires_targets(self):
        self.read.return_value = (None, "current")
        result = async_monitoring.lifecycle(".", "Run.md", "current", "start")
        self.assertEqual(result.code, EXIT_REFUSED)
        self.assertEqual(result.value["reason"], "no_targets")

    def test_authority_refusal_has_no_effect(self):
        self.authority.side_effect = LbError("not coordinator", EXIT_REFUSED)
        with self.assertRaisesRegex(LbError, "not coordinator"):
            async_monitoring.lifecycle(".", "Run.md", "current", "stop")

    def test_status_does_not_adopt_legacy_layout(self):
        self.doc.markdown_authority = False
        with self.assertRaisesRegex(LbError, "requires a managed Run"):
            async_monitoring.status(".", "Run.md")
        self.read.assert_not_called()


class ObservationSampleTests(unittest.TestCase):
    def setUp(self):
        self.a = {"session_id": "original-a"}
        self.b = {"session_id": "original-b"}
        self.value = {
            "id": "observation",
            "targets": [{"binding": binding} for binding in (self.a, self.b)],
            "cursors": [self.cursor(binding, 0) for binding in (self.a, self.b)],
            "events": [],
        }

    @staticmethod
    def cursor(binding, sequence):
        return {"binding": binding, "sequence": sequence, "question_identity": "transient"}

    @staticmethod
    def event(binding, key):
        return {"binding": binding, "event_id": key, "kind": "needs_input"}

    def test_replay_keeps_handling_and_distinct_same_state_events(self):
        first = self.event(self.a, "revision-1")
        next_revision = self.event(self.a, "revision-2")
        cursor = self.cursor(self.a, 2)
        added = observation.record_sample(self.value, 0, cursor, [first, next_revision])
        self.assertEqual(len(added), 2)
        added[0]["handling"] = "resolved"
        self.assertEqual(observation.record_sample(self.value, 0, cursor, [first]), [])
        self.assertEqual(self.value["events"][0]["handling"], "resolved")
        self.assertNotIn("question_identity", self.value["cursors"][0])
        self.assertIn("question_identity", cursor)

    def test_multiple_targets_do_not_share_deduplication_or_cursor(self):
        for index, binding in enumerate((self.a, self.b)):
            cursor = self.cursor(binding, index + 1)
            self.assertEqual(len(observation.record_sample(
                self.value, index, cursor, [self.event(binding, "same-source-id")]
            )), 1)
        self.assertNotEqual(self.value["events"][0]["id"], self.value["events"][1]["id"])
        self.assertEqual([c["sequence"] for c in self.value["cursors"]], [1, 2])

    def test_reused_binding_and_cursor_rewind_refuse_without_mutation(self):
        observation.record_sample(self.value, 0, self.cursor(self.a, 1), [])
        before = deepcopy(self.value)
        with self.assertRaisesRegex(LbError, "binding changed"):
            observation.record_sample(self.value, 0, self.cursor(self.a, 2), [self.event(self.b, "bad")])
        with self.assertRaisesRegex(LbError, "backwards"):
            observation.record_sample(self.value, 0, self.cursor(self.a, 0), [])
        self.assertEqual(before, self.value)
