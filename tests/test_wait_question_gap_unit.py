"""Question uncertainty belongs to the wait result, outside event deduplication."""

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from herdr_fixtures import target

from logbook_cli import wait_state
from logbook_cli.document import LbError
from logbook_cli.services import agent_observation, agent_wait
from logbook_cli.services.common import Result


class WaitQuestionGapTests(TestCase):
    def test_anonymous_event_cannot_send_an_answer_to_a_later_question(self):
        old = {"binding": target()["binding"], "kind": "needs_input"}
        current = dict(old, question={"id": "q2", "revision": "r2"})
        value = {
            "events": [
                {"id": "first", "observation": old, "handling": "pending"},
                {"id": "second", "observation": current, "handling": "pending"},
            ],
            "answers": [],
        }
        payload = {"question_id": "q2", "revision": "r2", "answer": "A"}

        def probe(doc, token, change, *, dry_run):
            self.assertTrue(dry_run)
            change(value)

        for preview in (True, False):
            with (
                self.subTest(preview=preview),
                patch.object(agent_observation, "load"),
                patch.object(agent_observation, "_input", return_value=payload),
                patch.object(agent_observation, "_answer_context", return_value=value),
                patch.object(agent_observation.observation, "action_lock"),
                patch.object(agent_observation.observation, "_change", side_effect=probe),
                patch.object(agent_wait.herdr, "inspect_question") as inspect,
                patch.object(agent_wait.herdr, "submit_question") as send,
            ):
                with self.assertRaisesRegex(LbError, "identity_missing.*native UI"):
                    agent_observation.answer_submit(
                        ".", "work.md", "first", "op", "input.json", "token", preview, "adapter"
                    )
                inspect.assert_not_called()
                send.assert_not_called()
                self.assertEqual(value["answers"], [])

    def test_anonymous_sample_reports_only_affected_target_without_an_event(self):
        targets = [target(1), target(2)]
        known = {"id": "first", "revision": "r1"}
        cursors = [
            dict(
                wait_state.initial(item),
                state="blocked",
                reported="needs_input",
                sequence=1,
                question_identity=known,
            )
            for item in targets
        ]
        interruption = agent_wait.Interruption()
        sampled = set()

        async def sample(index, cursor, events):
            sampled.add(index)
            if len(sampled) == len(targets):
                interruption.requested.set()

        async def native(binding, deadline):
            return known if binding == targets[0]["binding"] else None

        with (
            patch.object(agent_wait.herdr, "invoke_bounded", return_value={}),
            patch.object(agent_wait.herdr, "scope_machine", return_value="local"),
            patch.object(
                agent_wait.herdr,
                "binding_observation",
                side_effect=lambda binding, pane, agent: {
                    "binding": binding,
                    "state": "blocked",
                },
            ),
            patch.object(agent_wait.claude_questions, "observe_native", native),
        ):
            result = asyncio.run(
                agent_wait.observe_batch(
                    targets, cursors, [], [], 2, sample, interruption
                )
            ).value
        self.assertEqual(sampled, {0, 1})
        self.assertEqual(result["events"], [])
        self.assertIn("native UI", result["capability_gap"])
        self.assertEqual(result["capability_gap_targets"], [1])
        _, resumed, pending, unresolved = agent_wait.validate(result["next_input"])
        self.assertEqual((pending, unresolved), ([], []))
        for cursor in resumed:
            self.assertEqual(cursor["question_identity"], known)
            self.assertEqual(cursor["sequence"], 1)

    def test_managed_wait_reports_gap_even_after_another_stream_batch(self):
        item = target()
        value = {
            "id": "obs",
            "targets": [item],
            "cursors": [wait_state.initial(item)],
            "events": [],
            "answers": [],
        }
        for stream in (False, True):
            gap = Result(
                {
                    "reason": "change" if stream else "timeout",
                    "capability_gap": "Inspect the native UI.",
                    "capability_gap_targets": [0],
                }
            )
            with (
                self.subTest(stream=stream),
                patch(
                    "logbook_cli.services.common.load", return_value=SimpleNamespace()
                ),
                patch("logbook_cli.observation.read", return_value=(value, "t")),
                patch(
                    "logbook_cli.observation.listener_lock", return_value=nullcontext()
                ),
                patch("logbook_cli.observation._change", return_value=(value, "t")),
                patch.object(
                    agent_wait,
                    "wait_signals",
                    return_value=nullcontext(agent_wait.Interruption()),
                ),
                patch.object(
                    agent_wait,
                    "observe_all",
                    side_effect=[gap, Result({"reason": "interrupted"})],
                ),
                patch("logbook_cli.render.emit_jsonl") as emit,
            ):
                result = agent_wait.managed_wait(
                    ".", "work.md", 1, "t", False, stream=stream
                ).value
                self.assertEqual(result["new_events"], [])
                self.assertIn("native UI", result["capability_gap"])
                self.assertEqual(result["capability_gap_targets"], [0])
                if stream:
                    emit.assert_called_once()
                    end = emit.call_args.args[0]
                    self.assertEqual(end["type"], "listener_end")
                    self.assertEqual(end["capability_gap"], result["capability_gap"])
                    self.assertEqual(end["capability_gap_targets"], [0])
