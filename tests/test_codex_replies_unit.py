import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logbook_cli.adapters.codex_replies import (
    InvalidEvidenceType,
    Reply,
    read_reply,
    read_task_result,
)
from logbook_cli.document import LbError


class CodexReplyTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.cwd = self.root / "repo"
        self.session = "12345678-1234-1234-1234-123456789abc"
        self.journal = (
            self.root / "2026" / "01" / "01" / f"rollout-{self.session}.jsonl"
        )
        self.journal.parent.mkdir(parents=True)
        self.time = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
        self.prompt = "Run the authorized preparation check. Request ID: example"
        self.response = json.dumps(
            {"self_check": "example", "status": "passed", "evidence": "input exists"}
        )
        self.session_meta = {
            "type": "session_meta",
            "payload": {"id": self.session, "cwd": str(self.cwd)},
        }

    def message(self, role, text, *, phase="final_answer", stamp=None):
        return {
            "type": "response_item",
            "timestamp": stamp or self.time.isoformat(),
            "payload": {
                "type": "message",
                "role": role,
                "phase": phase,
                "status": "completed",
                "content": [
                    {
                        "type": "input_text" if role == "user" else "output_text",
                        "text": text,
                    }
                ],
            },
        }

    def lookup(self, *rows):
        self.journal.write_text(
            "".join(json.dumps(row) + "\n" for row in (self.session_meta, *rows))
        )
        return self.read_journal()

    def read_journal(self):
        return read_reply(
            self.session,
            self.cwd,
            "example",
            hashlib.sha256(self.prompt.encode()).hexdigest(),
            self.time,
            journal_root=self.root,
        )

    def event(self, kind, *, turn_id="turn-example", stamp=None, **payload):
        return {
            "type": "event_msg",
            "timestamp": stamp or self.time.isoformat(),
            "payload": {"type": kind, "turn_id": turn_id, **payload},
        }

    def unmarked_reply(self, text):
        reply = self.message("assistant", text)
        del reply["payload"]["phase"]
        del reply["payload"]["status"]
        return reply

    def turn_context(self, cwd, *, turn_id="turn-example"):
        return {
            "type": "turn_context",
            "timestamp": self.time.isoformat(),
            "payload": {"turn_id": turn_id, "cwd": str(cwd)},
        }

    def native_turn(self):
        return (
            self.event("task_started"),
            self.message("user", self.prompt),
            self.unmarked_reply(self.response),
            self.event(
                "task_complete",
                stamp=(self.time + timedelta(seconds=1)).isoformat(),
                last_agent_message=self.response,
            ),
        )

    def test_native_completion_confirms_unmarked_assistant_reply(self):
        observed = self.lookup(*self.native_turn())
        self.assertIsNotNone(observed)
        self.assertEqual(observed.status, "passed")
        self.assertEqual(observed.evidence, "input exists")
        self.assertEqual(observed.observed_at, (self.time + timedelta(seconds=1)).isoformat())
        self.assertEqual(observed.digest, hashlib.sha256(self.response.encode()).hexdigest())

    def test_native_observation_leaves_the_journal_unchanged(self):
        observed = self.lookup(*self.native_turn())
        before = self.journal.read_bytes()
        self.assertEqual(self.read_journal(), observed)
        self.assertEqual(self.journal.read_bytes(), before)

    def test_same_turn_working_directory_mismatch_leaves_reply_unverified(self):
        start, user, reply, complete = self.native_turn()
        foreign = self.turn_context(self.root / "other-repo")
        matching = self.turn_context(self.cwd)
        older_start = self.event("task_started", stamp="2026-01-01T11:59:59Z")
        final_reply = self.message("assistant", self.response)
        for case, rows in {
            "context before prompt": (start, foreign, user, reply, complete),
            "context after prompt": (start, user, foreign, reply, complete),
            "context after assistant": (start, user, reply, foreign, complete),
            "conflicting snapshots": (start, foreign, user, matching, reply, complete),
            "explicit final reply": (start, foreign, user, final_reply),
            "explicit final reply in an older turn": (older_start, foreign, user, final_reply),
        }.items():
            with self.subTest(case=case):
                self.assertIsNone(self.lookup(*rows))

    def test_matching_or_unrelated_turn_context_preserves_reply_attribution(self):
        start, user, reply, complete = self.native_turn()
        prior = self.event("task_started", turn_id="prior")
        prior_context = self.turn_context(self.root / "other-repo", turn_id="prior")
        for case, rows in {
            "matching context": (start, self.turn_context(self.cwd), user, reply, complete),
            "explicit final reply": (
                start, self.turn_context(self.cwd), user, self.message("assistant", self.response),
            ),
            "historical context missing": (start, user, reply, complete),
            "prior turn context": (prior, prior_context, start, user, reply, complete),
            "unrelated turn context": (start, user, prior_context, reply, complete),
        }.items():
            with self.subTest(case=case):
                self.assertIsNotNone(self.lookup(*rows))

    def test_native_completion_requires_the_original_request_and_prompt(self):
        start, user, reply, complete = self.native_turn()
        requested = self.response.replace('"example"', '"other"')
        for case, rows in {
            "wrong request": (
                start, user, self.unmarked_reply(requested),
                self.event("task_complete", last_agent_message=requested),
            ),
            "wrong prompt": (start, self.message("user", "Other preparation"), reply, complete),
            "older prompt": (
                start, self.message("user", self.prompt, stamp="2026-01-01T11:59:59Z"), reply, complete
            ),
            "later prompt": (start, user, reply, self.message("user", "Later request"), complete),
        }.items():
            with self.subTest(case=case):
                self.assertIsNone(self.lookup(*rows))

    def test_native_completion_requires_the_same_finished_turn_and_last_message(self):
        start, user, reply, complete = self.native_turn()
        for case, rows in {
            "missing completion": (start, user, reply),
            "missing start": (user, reply, complete),
            "older start": (
                self.event("task_started", stamp="2026-01-01T11:59:59Z"), user, reply, complete,
            ),
            "missing assistant": (start, user, complete),
            "different completion turn": (
                start, user, reply,
                self.event("task_complete", turn_id="other", last_agent_message=self.response),
            ),
            "new turn before reply": (
                start, user, self.event("task_started", turn_id="other"), reply,
                self.event("task_complete", turn_id="other", last_agent_message=self.response),
            ),
            "aborted turn": (start, user, reply, self.event("turn_aborted"), complete),
            "failed turn": (
                start, user, reply,
                self.event("task_complete", error={"message": "failed"}, last_agent_message=self.response),
            ),
            "different completion text": (
                start, user, reply, self.event("task_complete", last_agent_message="other text"),
            ),
            "superseded assistant": (
                start, user, reply, self.message("assistant", "Later message", phase="commentary"), complete,
            ),
            "completion before reply timestamp": (
                start, user, {**reply, "timestamp": (self.time + timedelta(seconds=2)).isoformat()}, complete,
            ),
        }.items():
            with self.subTest(case=case):
                self.assertIsNone(self.lookup(*rows))

    def test_only_correlated_final_assistant_reply_counts(self):
        user = self.message("user", self.prompt)
        reply = self.message("assistant", self.response)
        observed = self.lookup(user, reply)
        self.assertEqual(observed.status, "passed")
        self.assertEqual(observed.evidence, "input exists")
        for events in (
            (reply,),
            (user, self.message("user", self.response)),
            (user, self.message("assistant", self.response, phase="commentary")),
            (user, self.message("user", "later request"), reply),
            (
                user,
                self.message("assistant", self.response.replace("example", "other")),
            ),
            (self.message("user", self.prompt, stamp="2026-01-01T11:00:00Z"), reply),
        ):
            with self.subTest(events=events):
                self.assertIsNone(self.lookup(*events))

    def test_only_wrong_evidence_type_produces_a_field_diagnostic(self):
        user = self.message("user", self.prompt)
        for evidence in ({"lines": 2}, ["input exists"], 2, True, None):
            with self.subTest(evidence=evidence):
                response = json.dumps(
                    {"self_check": "example", "status": "passed", "evidence": evidence}
                )
                result = self.lookup(user, self.message("assistant", response))
                self.assertEqual(result, InvalidEvidenceType(self.time))
        for response in (
            self.response.replace("input exists", " "),
            '{"self_check":"example","status":"passed"}',
            '{"self_check":"example","status":"pending","evidence":{}}',
            '{"self_check":"example","status":"passed","evidence":{},"extra":0}',
            '{"self_check":"example","status":"passed","evidence":{},"evidence":{}}',
        ):
            with self.subTest(response=response):
                self.assertIsNone(self.lookup(user, self.message("assistant", response)))

    def test_invalid_evidence_requires_attribution_and_completion(self):
        user = self.message("user", self.prompt)
        response = '{"self_check":"example","status":"passed","evidence":{"lines":2}}'
        final = self.message("assistant", response)
        start = self.event("task_started")
        unmarked = self.unmarked_reply(response)
        completion = self.event("task_complete", last_agent_message=response)
        self.assertEqual(
            self.lookup(start, user, unmarked, completion), InvalidEvidenceType(self.time)
        )
        for rows in (
            (user, self.message("assistant", response.replace("example", "other"))),
            (self.message("user", "different prompt"), final),
            (user, self.message("assistant", response, phase="commentary")),
            (start, user, unmarked),
            (start, user, unmarked, self.event("task_complete", turn_id="other",
                                               last_agent_message=response)),
            (start, user, self.turn_context(self.root / "other-repo"), final),
            (start, user, self.event("turn_aborted"), final),
            (start, user, self.event("task_started", turn_id="other"), final),
            (user, self.message("user", "different prompt", stamp="2026-01-01T11:00:00Z"), final),
        ):
            with self.subTest(rows=rows):
                self.assertIsNone(self.lookup(*rows))

    def test_journal_identity_and_working_directory_must_match(self):
        for field, value in {"id": "other-session", "cwd": str(self.root / "other-repo")}.items():
            with (
                self.subTest(field=field),
                patch.dict(self.session_meta["payload"], {field: value}),
                self.assertRaisesRegex(LbError, "session or work directory changed"),
            ):
                self.lookup(*self.native_turn())

    def test_channel_requires_session_metadata_even_before_a_reply_exists(self):
        self.journal.touch()
        with self.assertRaisesRegex(LbError, "session metadata"):
            read_reply(
                self.session, self.cwd, "example", "digest", self.time,
                journal_root=self.root,
            )
        self.assertIsNone(self.lookup())


    def test_operation_result_requires_matching_prompt_result_and_terminal_turn(self):
        digest = hashlib.sha256(b"result bytes").hexdigest()
        result = json.dumps({"operation_id": "op", "result_sha256": digest})
        reply = self.message("assistant", result)
        complete = self.event("task_complete", last_agent_message=result)
        user = self.message("user", self.prompt, phase=None)
        start = self.event("task_started")

        def check(*rows, expected_turn=None):
            self.journal.write_text("".join(
                json.dumps(row) + "\n" for row in (self.session_meta, *rows)
            ))
            return read_task_result(
                self.session, self.cwd, "op", hashlib.sha256(self.prompt.encode()).hexdigest(),
                self.time, digest, journal_root=self.root, expected_turn=expected_turn,
            )

        self.assertEqual(check(start, user, reply, complete, expected_turn="turn-example").evidence, digest)
        self.assertIsNone(check(start, user, reply, complete, expected_turn="different-turn"))
        self.assertIsNone(check(start, user, reply))
        self.assertIsNone(check(start, self.message("user", "different prompt"), reply, complete))
        self.assertIsNone(check(start, user, self.message("user", result), complete))
        self.assertIsNone(check(start, user, reply, self.event(
            "task_complete", turn_id="other", last_agent_message=result,
        )))
        altered = json.dumps({"operation_id": "op", "result_sha256": "different"})
        self.assertIsNone(check(start, user, self.message("assistant", altered), self.event(
            "task_complete", last_agent_message=altered,
        )))


    def test_readiness_can_find_exact_later_completed_assistant_turn(self):
        marker = "ready-for-grant"
        rows = []
        for turn, response in (("previous", "other"), ("current", marker)):
            rows.extend([
                self.event("task_started", turn_id=turn),
                self.message("user", "readiness check", phase=None),
                self.message("assistant", response),
                self.event("task_complete", turn_id=turn, last_agent_message=response),
            ])
        self.lookup(*rows)
        proof = read_reply(
            self.session, self.cwd, "", None, self.time, journal_root=self.root,
            decode_reply=lambda text, _, when: (
                Reply("passed", when.isoformat(), "digest", "") if text == marker else None
            ),
            require_completed_turn=True, continue_after_no_match=True,
        )
        self.assertIsInstance(proof, Reply)
