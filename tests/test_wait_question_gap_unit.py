"""Question uncertainty belongs to the wait result, outside event deduplication."""

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from herdr_fixtures import target

from logbook_cli import wait_state
from logbook_cli.services import agent_wait
from logbook_cli.services.common import Result


class WaitQuestionGapTests(TestCase):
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
