import copy
import unittest

from logbook_cli import observation
from logbook_cli.document import LbError


class AnswerCorrelationTests(unittest.TestCase):
    def state(self, question_id="q1"):
        observed = {"kind": "needs_input", "binding": {}}
        if question_id is not None:
            observed["question"] = {"id": question_id}
        return {
            "events": [{"id": "event", "handling": "pending", "observation": observed}],
            "answers": [],
        }

    def correlation(self, question_id="q1"):
        result = {
            "answer_digest": "a" * 64,
            "execution_owner": "operator",
            "evidence": ["evidence"],
        }
        if question_id is not None:
            result["question_id"] = question_id
        return result

    def intent(self, state, question_id="q1", create=True):
        return observation.answer_intent(
            state,
            "event",
            "operation",
            "external",
            "b" * 64,
            self.correlation(question_id),
            create=create,
        )

    def receipt(self, question_id="q1", outcome="confirmed"):
        return {
            key: value
            for key, value in self.correlation(question_id).items()
            if key != "execution_owner"
        } | {"receipt_id": "receipt", "outcome": outcome}

    def legacy(self):
        state = self.state("q2")
        self.intent(state, "q2")
        state["events"][0]["observation"]["question"]["id"] = "q1"
        return state

    def test_conflicting_intent_refuses_preview_and_creation_without_mutation(self):
        for create in (False, True):
            with self.subTest(create=create):
                state = self.state()
                before = copy.deepcopy(state)
                with self.assertRaisesRegex(LbError, "different native question"):
                    self.intent(state, "q2", create)
                self.assertEqual(state, before)

    def test_legacy_conflicting_replay_refuses_preview_and_creation(self):
        for create in (False, True):
            with self.subTest(create=create):
                state = self.legacy()
                before = copy.deepcopy(state)
                with self.assertRaisesRegex(LbError, "different native question"):
                    self.intent(state, "q2", create)
                self.assertEqual(state, before)

    def test_legacy_conflicting_confirmation_preserves_event_and_answer(self):
        for status in ("unknown", "submitted"):
            with self.subTest(status=status):
                state = self.legacy()
                state["answers"][0]["status"] = status
                before = copy.deepcopy(state)
                with self.assertRaisesRegex(LbError, "different native question"):
                    observation.answer_receipt(
                        state, "operation", self.receipt("q2"), "caller"
                    )
                self.assertEqual(state, before)

    def test_optional_ids_and_matching_ids_confirm_and_replay(self):
        for event_id, answer_id in (
            ("q1", "q1"),
            ("q1", None),
            (None, "q2"),
            (None, None),
        ):
            with self.subTest(event_id=event_id, answer_id=answer_id):
                state = self.state(event_id)
                self.intent(state, answer_id)
                receipt = self.receipt(answer_id)
                answer = observation.answer_receipt(
                    state, "operation", receipt, "caller"
                )
                self.assertEqual(state["events"][0]["handling"], "resolved")
                self.assertEqual(
                    observation.answer_receipt(state, "operation", receipt, "caller"),
                    answer,
                )
                self.assertEqual(self.intent(state, answer_id), answer)

    def test_legacy_conflict_can_reconcile_non_submission(self):
        state = self.legacy()
        receipt = self.receipt("q2", "not_submitted") | {
            "non_submission": "executor stopped before sending",
            "executor_terminated": True,
        }
        observation.answer_receipt(state, "operation", receipt, "caller")
        self.assertEqual(state["answers"][0]["status"], "not_submitted")
        self.assertEqual(state["events"][0]["handling"], "pending")

    def test_pending_attempt_still_blocks_new_operation(self):
        for status in ("unknown", "submitted"):
            state = self.state()
            self.intent(state)
            state["answers"][0]["status"] = status
            with self.assertRaisesRegex(LbError, "delivery_unresolved"):
                observation.answer_intent(
                    state,
                    "event",
                    "other",
                    "external",
                    "c" * 64,
                    self.correlation(),
                    create=True,
                )

    def test_conflicting_legacy_submission_stays_pending(self):
        state = self.legacy()
        observation.answer_receipt(
            state, "operation", self.receipt("q2", "submitted"), "caller"
        )
        self.assertEqual(state["answers"][0]["status"], "submitted")
        self.assertEqual(state["events"][0]["handling"], "pending")

    def test_mismatched_receipt_and_unproven_non_submission_preserve_state(self):
        state = self.state()
        self.intent(state)
        for receipt in (
            self.receipt("q2"),
            self.receipt() | {"answer_digest": "c" * 64},
            self.receipt(outcome="not_submitted"),
            self.receipt(outcome="not_submitted") | {"non_submission": "not sent"},
        ):
            with self.subTest(receipt=receipt):
                before = copy.deepcopy(state)
                with self.assertRaises(LbError):
                    observation.answer_receipt(state, "operation", receipt, "caller")
                self.assertEqual(state, before)
