"""Proposed pure reducer seam: initial(target), observe(context, observation).

observe returns (new_context, events). No clocks, I/O or Task writes occur here.
The seam is private and recorded in the implementation plan, not a public adapter.
"""

import copy
import importlib.util
import unittest

from herdr_fixtures import target


class WaitStateTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(
            importlib.util.find_spec("logbook_cli.wait_state"),
            "T038 pure reducer is not implemented",
        )
        from logbook_cli import wait_state

        self.reducer = wait_state
        self.target = target()

    def trace(self, baseline, states):
        item = copy.deepcopy(self.target)
        item["baseline"]["state"] = baseline
        context = self.reducer.initial(item)
        events = []
        for index, state in enumerate(states):
            snapshot = {
                "binding": item["binding"],
                "state": state,
                "observed_at": f"2026-01-01T00:00:{index + 1:02}Z",
            }
            previous = context
            before = copy.deepcopy(context)
            context, emitted = self.reducer.observe(context, snapshot)
            self.assertEqual(previous, before, "Reducer must not mutate its input")
            events.extend(emitted)
        return context, events

    def test_idle_done_seen_flips_never_complete_work(self):
        _, events = self.trace("idle", ["idle", "done", "idle"])
        self.assertFalse(any(e["kind"] == "settled" for e in events))

    def test_one_settled_event_per_observed_cycle(self):
        _, events = self.trace("working", ["idle", "done", "working", "idle"])
        settled = [e for e in events if e["kind"] == "settled"]
        self.assertEqual(len(settled), 2)
        self.assertEqual(len({e["event_id"] for e in settled}), 2)

    def test_new_blocked_once_and_new_cycle_can_block_again(self):
        _, events = self.trace("idle", ["blocked", "blocked", "working", "blocked"])
        self.assertEqual(len([e for e in events if e["kind"] == "needs_input"]), 2)

    def test_initial_blocked_is_reported_once(self):
        _, events = self.trace("blocked", ["blocked", "blocked"])
        self.assertEqual(len([e for e in events if e["kind"] == "needs_input"]), 1)

    def test_native_question_identity_is_preserved_in_detected_event(self):
        context = self.reducer.initial(self.target)
        native = {
            "id": "native-question",
            "revision": "native-revision",
            "questions": [],
        }
        _, events = self.reducer.observe(
            context,
            {
                "binding": self.target["binding"],
                "state": "blocked",
                "observed_at": "2026-01-01T00:00:01Z",
                "question": native,
            },
        )
        self.assertEqual(events[0]["question"], native)
        self.assertIsNot(events[0]["question"], native)

    def test_consecutive_questions_and_revisions_survive_reload(self):
        import json

        context = self.reducer.initial(self.target)
        saved = []
        for identity in (("first", "r1"), ("first", "r1"),
                         ("second", "r1"), ("second", "r2")):
            context, events = self.reducer.observe(context, {
                "binding": self.target["binding"], "state": "blocked",
                "question": dict(zip(("id", "revision"), identity)),
            })
            saved.extend(events)
            context = json.loads(json.dumps(context))
            self.assertTrue(self.reducer.cursor_fields_valid(context, self.target))
        self.assertEqual(len(saved), 3)
        self.assertEqual(len({e["event_id"] for e in saved}), 3)
        self.assertEqual(saved[0]["question"]["id"], "first")

    def test_anonymous_to_known_and_temporary_identity_loss(self):
        context = self.reducer.initial(self.target)
        snapshot = {"binding": self.target["binding"], "state": "blocked"}
        context, events = self.reducer.observe(context, snapshot)
        self.assertIn("native UI", events[0]["capability_gap"])
        known = {**snapshot, "question": {"id": "first", "revision": "r1"}}
        context, events = self.reducer.observe(context, known)
        self.assertEqual(len(events), 1)
        for sample in (snapshot, known, {**known, "question": {
            "id": "first", "revision": "r1", "questions": ["changed text"],
        }}):
            context, events = self.reducer.observe(context, sample)
            self.assertEqual(events, [])

    def test_legacy_blocked_cursor_adopts_known_identity_once(self):
        context = self.reducer.initial(self.target)
        context.update(state="blocked", reported="needs_input", sequence=1)
        snapshot = {"binding": self.target["binding"], "state": "blocked",
                    "question": {"id": "first", "revision": "r1"}}
        context, events = self.reducer.observe(context, snapshot)
        self.assertEqual(len(events), 1)
        _, events = self.reducer.observe(context, snapshot)
        self.assertEqual(events, [])

    def test_incomplete_identity_does_not_invent_new_questions(self):
        context = self.reducer.initial(self.target)
        for index, question in enumerate((
            {"id": "first"}, {"revision": "r1"},
            {"id": "second", "revision": " "}, None,
        )):
            context, events = self.reducer.observe(context, {
                "binding": self.target["binding"], "state": "blocked",
                "question": question,
            })
            self.assertEqual(len(events), int(index == 0))
            self.assertNotIn("question_identity", context)
        for invalid in (None, {}, {"id": "first"},
                        {"id": "first", "revision": "r1", "extra": True}):
            self.assertFalse(self.reducer.cursor_fields_valid(
                {**context, "question_identity": invalid}, self.target
            ))

    def test_question_change_cannot_override_retired_binding(self):
        context = self.reducer.initial(self.target)
        context["reported"] = "identity_changed"
        _, events = self.reducer.observe(context, {
            "binding": self.target["binding"], "state": "blocked",
            "question": {"id": "first", "revision": "r1"},
        })
        self.assertEqual(events, [])

    def test_managed_identity_recovery_uses_exact_cursor_event_even_if_resolved(self):
        from logbook_cli.services.agent_wait import restore_question_identity

        snapshot = {"binding": self.target["binding"], "state": "blocked",
                    "question": {"id": "first", "revision": "r1"}}
        context, events = self.reducer.observe(self.reducer.initial(self.target), snapshot)
        context.pop("question_identity")
        saved = [{"observation": events[0], "handling": "resolved",
                  "history": [{"action": "obsolete"}]}]
        before = copy.deepcopy((context, saved))
        restored = restore_question_identity(context, saved)
        self.assertEqual((context, saved), before)
        _, repeated = self.reducer.observe(restored, snapshot)
        self.assertEqual(repeated, [])
        _, new = self.reducer.observe(restored, {**snapshot, "question": {
            "id": "second", "revision": "r1",
        }})
        self.assertEqual(len(new), 1)
        for changes in ({"event_id": "unrelated"}, {"binding": {}},
                        {"state": "working"}, {"kind": "settled"},
                        {"question": {}}, {"question": {"id": "first"}}):
            recovered = restore_question_identity(context, [
                {"observation": {**events[0], **changes}},
            ])
            self.assertNotIn("question_identity", recovered)
        for records in ([], saved * 2):
            self.assertNotIn("question_identity", restore_question_identity(
                context, records
            ))
        for changes in ({"sequence": 2}, {"state": "working"},
                        {"reported": "observation_gap"}):
            self.assertNotIn("question_identity", restore_question_identity(
                {**context, **changes}, saved
            ))

    def test_unknown_is_not_exit_or_completion(self):
        _, events = self.trace("working", ["unknown", "unknown"])
        self.assertFalse(any(e["kind"] in {"settled", "exited"} for e in events))

    def test_exit_is_observation_not_task_completion(self):
        _, events = self.trace("working", ["exited"])
        self.assertEqual([e["kind"] for e in events], ["exited"])

    def test_initial_exited_baseline_reports_exit_once_on_first_sample(self):
        item = copy.deepcopy(self.target)
        item["baseline"] = {
            "state": "exited",
            "observed_at": "2026-01-01T00:00:00Z",
        }
        context = self.reducer.initial(item)
        self.assertEqual(context["state"], "exited")
        self.assertFalse(context["armed"])
        self.assertIsNone(context["reported"])
        sample = {"binding": item["binding"], "state": "exited"}
        context, events = self.reducer.observe(context, sample)
        self.assertEqual([event["kind"] for event in events], ["exited"])
        self.assertEqual(context["reported"], "exited")
        _, repeated = self.reducer.observe(context, sample)
        self.assertEqual(repeated, [])

    def test_changed_identity_cannot_complete_old_cycle(self):
        context = self.reducer.initial(self.target)
        changed = copy.deepcopy(self.target["binding"])
        changed["session_id"] = "replacement-session"
        _, events = self.reducer.observe(
            context,
            {
                "binding": changed,
                "state": "idle",
                "observed_at": "2026-01-01T00:00:01Z",
            },
        )
        self.assertEqual([e["kind"] for e in events], ["identity_changed"])

    def test_retained_context_suppresses_duplicate_after_serialization(self):
        import json

        context, events = self.trace("working", ["idle"])
        self.assertEqual([e["kind"] for e in events], ["settled"])
        context = json.loads(json.dumps(context))
        _, repeated = self.reducer.observe(
            context,
            {
                "binding": self.target["binding"],
                "state": "idle",
                "observed_at": "2026-01-01T00:00:02Z",
            },
        )
        self.assertFalse(any(e["kind"] == "settled" for e in repeated))

    def test_identity_loss_stays_retired_when_old_session_reappears(self):
        context = self.reducer.initial(self.target)
        changed = {**self.target["binding"], "session_id": "new-session"}
        context, events = self.reducer.observe(
            context, {"binding": changed, "state": "working"}
        )
        self.assertEqual(events[0]["kind"], "identity_changed")
        for state in ("working", "idle", "blocked"):
            context, events = self.reducer.observe(
                context, {"binding": self.target["binding"], "state": state}
            )
            self.assertEqual(events, [])

    def test_lost_baseline_does_not_claim_replay(self):
        item = copy.deepcopy(self.target)
        item.pop("baseline")
        context = self.reducer.initial(item)
        _, events = self.reducer.observe(
            context,
            {
                "binding": item["binding"],
                "state": "idle",
                "observed_at": "2026-01-01T00:00:01Z",
            },
        )
        self.assertTrue(
            any(
                e["kind"] == "observation_gap" and e["correlation"] != "observed"
                for e in events
            )
        )
        self.assertFalse(any(e["kind"] == "settled" for e in events))

    def test_dispatched_completion_between_samples_survives_resume(self):
        import json

        binding = self.target["binding"]
        context = self.reducer.initial(self.target)
        terminal = "example-terminal"
        first = {
            "binding": binding,
            "state": "done",
            "terminal_id": terminal,
            "state_change_seq": 10,
            "completion_seq": 10,
        }
        context, events = self.reducer.observe(context, first)
        self.assertEqual([event["kind"] for event in events], ["settled"])
        dispatch = {
            "operation_id": "next",
            "baseline": {
                "terminal_id": terminal,
                "state_change_seq": 10,
            },
        }
        context, events = self.reducer.observe(context, first, dispatch=dispatch)
        self.assertEqual(events, [])
        second = {**first, "state_change_seq": 12, "completion_seq": 12}
        context, events = self.reducer.observe(context, second, dispatch=dispatch)
        self.assertEqual([event["kind"] for event in events], ["settled"])
        self.assertEqual(events[0]["operation_id"], "next")
        self.assertEqual(events[0]["native_completion"], {
            "terminal_id": terminal, "state_change_seq": 12,
        })
        context = json.loads(json.dumps(context))
        _, events = self.reducer.observe(context, second, dispatch=dispatch)
        self.assertEqual(events, [])

    def test_dispatched_completion_with_missing_or_discontinuous_evidence_reports_gap(
        self,
    ):
        binding = self.target["binding"]
        first = {
            "binding": binding,
            "state": "done",
            "terminal_id": "example-terminal",
            "state_change_seq": 10,
            "completion_seq": 10,
        }
        context, _ = self.reducer.observe(self.reducer.initial(self.target), first)
        baseline = {"terminal_id": first["terminal_id"], "state_change_seq": 10}
        for receipt, sample in (
            (None, first),
            (
                baseline,
                {
                    **first,
                    "terminal_id": "replacement",
                    "state_change_seq": 20,
                    "completion_seq": 20,
                },
            ),
            (baseline, {**first, "state_change_seq": 9, "completion_seq": 9}),
            (baseline, {**first, "state_change_seq": 12, "completion_seq": 10}),
        ):
            with self.subTest(receipt=receipt, sample=sample):
                dispatch = {"operation_id": "next", "baseline": receipt}
                changed, events = self.reducer.observe(
                    context, sample, dispatch=dispatch
                )
                self.assertEqual([e["kind"] for e in events], ["observation_gap"])
                _, events = self.reducer.observe(changed, sample, dispatch=dispatch)
                self.assertEqual(events, [])
        _, events = self.reducer.observe(
            context,
            {**first, "binding": {**binding, "session_id": "replacement"}},
            dispatch={"operation_id": "next", "baseline": baseline},
        )
        self.assertEqual([e["kind"] for e in events], ["identity_changed"])

    def test_completion_sampled_before_receipt_publication_is_not_repeated(self):
        binding = self.target["binding"]
        first = {
            "binding": binding,
            "state": "done",
            "terminal_id": "example-terminal",
            "state_change_seq": 12,
            "completion_seq": 12,
        }
        context, events = self.reducer.observe(self.reducer.initial(self.target), first)
        self.assertEqual([event["kind"] for event in events], ["settled"])
        self.assertEqual(events[0]["native_completion"], {
            "terminal_id": "example-terminal", "state_change_seq": 12,
        })
        self.assertNotIn("operation_id", events[0])
        dispatch = {
            "operation_id": "in-flight",
            "baseline": {
                "terminal_id": first["terminal_id"],
                "state_change_seq": 10,
            },
        }
        context, events = self.reducer.observe(context, first, dispatch=dispatch)
        self.assertEqual(events, [])
        self.assertEqual(context.get("dispatch_id"), "in-flight")
