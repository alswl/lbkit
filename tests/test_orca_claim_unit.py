import tempfile
import unittest
from contextlib import ExitStack, nullcontext
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from logbook_cli import unified
from logbook_cli.adapters import orca
from logbook_cli.document import LbError
from logbook_cli.services import orca_claim


class OrcaClaimTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        (self.root / "instructions").write_bytes(b"private instruction\r\n")
        self.session = "orca_session_id:original"
        self.challenge = "generated-challenge"
        assignee = {"kind": "agent", "subject_id": "worker"}
        binding = dict(adapter="orca", session_id=self.session, assignment_revision=2,
                       subject=assignee)
        self.task = dict(assignee=assignee, assignment_revision=2, current_binding_id="B",
                         execution_bindings={"B": binding})
        self.run = dict(identity={"run_id": "R"}, execution={"tasks": {"T": self.task}})
        self.old = {"kind": "message", "role": "user", "text": "previous"}
        self.baseline = self.snapshot(self.old)
        self.operation = {
            "id": "O", "outcome": "submitted", "receipt": {"message_id": "M"},
            "request": {
                "run_id": "R", "task_id": "T", "binding_id": "B",
                "session_id": self.session, "binding_digest": unified.digest(binding),
                "message_digest": sha256(b"private instruction\r\n").hexdigest(),
            },
            "claim": orca_claim.initial("instructions", self.challenge, self.baseline),
        }
        self.started_entry = {
            "kind": "message", "role": "assistant",
            "text": orca_claim.marker(self.operation, self.challenge, "started"),
        }
        self.reply = self.snapshot(self.old, self.started_entry)

    def snapshot(self, *entries):
        return orca.transcript_snapshot({
            "orcaSessionId": "original", "limited": False, "state": "done",
            "entries": list(entries),
        }, self.session)

    def accept(self, operation=None, reply=None, challenge=None):
        return orca_claim.accept(
            self.root, self.run, operation or self.operation, self.session,
            challenge or self.challenge, reply or self.reply,
        )

    def test_started_returns_the_exact_digest_bound_original_once(self):
        started, body = self.accept()
        self.assertEqual(body, "private instruction\r\n")
        self.assertEqual(orca_claim.status(started), "started")
        self.assertEqual(started["claim"]["started"]["position"], 1)
        with self.assertRaisesRegex(LbError, "cannot be claimed"):
            self.accept(operation=started)
        self.assertEqual(orca_claim.status(self.operation), "awaiting_claim")

    def test_content_change_and_unverified_input_never_claim(self):
        with self.assertRaisesRegex(LbError, "not an assistant"):
            self.accept(reply=self.snapshot(self.old, self.started_entry | {"role": "user"}))
        with self.assertRaisesRegex(LbError, "unavailable"):
            self.accept(reply=self.reply | {"session_id": "orca_session_id:replacement"})
        with self.assertRaisesRegex(LbError, "challenge"):
            self.accept(challenge="unrelated")
        (self.root / "instructions").write_text("changed")
        with self.assertRaisesRegex(LbError, "changed"):
            self.accept()
        self.assertIsNone(self.operation["claim"]["started"])

    def test_truncation_changed_prefix_and_duplicate_challenge_refuse(self):
        with self.assertRaisesRegex(LbError, "empty and limited"):
            orca.transcript_snapshot({
                "orcaSessionId": "original", "limited": True, "entries": [],
            }, self.session)
        with self.assertRaisesRegex(LbError, "strictly extend"):
            self.accept(reply=self.snapshot(self.old | {"text": "rewritten"}, self.started_entry))
        with self.assertRaisesRegex(LbError, "ambiguous"):
            self.accept(reply=self.snapshot(self.old, self.started_entry, self.started_entry))
        with self.assertRaisesRegex(LbError, "unavailable"):
            self.accept(reply=self.reply | {"state": "working"})

    def test_unknown_delivery_remains_ineligible(self):
        with self.assertRaisesRegex(LbError, "cannot be claimed"):
            self.accept(operation=self.operation | {"outcome": "unknown", "receipt": None})

    def test_result_requires_extension_of_started_snapshot_and_current_binding(self):
        started, _ = self.accept()
        result = "completed with evidence"
        digest = sha256(result.encode()).hexdigest()
        entry = self.started_entry | {
            "text": orca_claim.marker(started, self.challenge, "result", digest),
        }
        with self.assertRaisesRegex(LbError, "strictly extend"):
            orca_claim.complete(
                self.run, started, self.session, self.challenge, self.snapshot(self.old, entry), result,
            )
        reply = self.snapshot(self.old, self.started_entry, entry)
        finished = orca_claim.complete(
            self.run, started, self.session, self.challenge, reply, result,
        )
        self.assertEqual(orca_claim.status(finished), "result")
        self.assertEqual(finished["claim"]["result"]["sha256"], digest)
        with self.assertRaisesRegex(LbError, "eligible result"):
            orca_claim.complete(self.run, finished, self.session, self.challenge, reply, result)
        self.task["assignment_revision"] = 3
        with self.assertRaisesRegex(LbError, "no longer grants"):
            orca_claim.complete(self.run, started, self.session, self.challenge, reply, result)

    def test_transaction_does_not_publish_changed_peer_or_repeat_claim(self):
        operation = self.operation | {"notification": {"notice": "notice"}}
        self.run["execution"]["operations"] = {"O": operation}
        doc = SimpleNamespace(root=self.root, path=self.root / "log.md", data=b"log")
        task = SimpleNamespace(human=False, effective_state="active")
        with ExitStack() as stack:
            overrides = {
                "repository.read_document": doc,
                "repository.require_synced": (doc, task),
                "unified.writer": nullcontext(),
                "unified.locate": (self.root / "run.json", self.run),
                "document.require_preflight_clear": None,
                "lifecycle.get": {"value": "active"},
                "task_identity.task_dependencies": [],
                "execution.require_delegation": None,
                "services.orca_ownership.reserve": nullcontext(),
                "adapters.orca.inspect": {},
                "adapters.orca.transcript": self.reply,
            }
            for name, value in overrides.items():
                stack.enter_context(patch(f"logbook_cli.{name}", return_value=value))
            publish = stack.enter_context(patch.object(unified, "publish_run"))
            token = unified.section_token(self.run, "execution")
            with self.assertRaisesRegex(LbError, "peer changed"):
                orca_claim.transition(
                    self.root, str(doc.path), "O", token, challenge=self.challenge,
                    verify_peer=Mock(side_effect=[self.session, "replacement"]),
                )
            publish.assert_not_called()
            self.assertIs(self.run["execution"]["operations"]["O"], operation)
            returned = orca_claim.transition(
                self.root, str(doc.path), "O", token, challenge=self.challenge,
                verify_peer=Mock(return_value=self.session),
            )
            publish.assert_called_once()
            self.assertIn("instruction", returned)
            self.assertEqual(self.run["execution"]["facts"][0]["outcome"], "started")
            with self.assertRaisesRegex(LbError, "version conflict"):
                orca_claim.transition(
                    self.root, str(doc.path), "O", token, challenge=self.challenge,
                    verify_peer=Mock(return_value=self.session),
                )
            publish.assert_called_once()


    def test_original_message_id_and_notice_must_both_match(self):
        operation = self.operation | {"notification": {"notice": "notice"}}
        self.run["execution"]["operations"] = {"O": operation}
        self.assertIs(orca_claim.notice_operation(self.run, "notice", "M"), operation)
        with self.assertRaisesRegex(LbError, "No unique"):
            orca_claim.notice_operation(self.run, "notice", "forwarded-message")
        with self.assertRaisesRegex(LbError, "No unique"):
            orca_claim.notice_operation(self.run, "copied-notice", "M")

    def test_tool_entry_cannot_supply_challenge_and_new_turn_can_use_prior_reply(self):
        tool = self.started_entry | {"kind": "tool", "role": "assistant"}
        with self.assertRaisesRegex(LbError, "not an assistant"):
            self.accept(reply=self.snapshot(self.old, tool))
        following_user = {"kind": "message", "role": "user", "text": "Continue"}
        snapshot = self.snapshot(self.old, self.started_entry, following_user) | {"state": "working"}
        started, _ = self.accept(reply=snapshot)
        self.assertEqual(orca_claim.status(started), "started")


    def test_preparation_pins_stable_boundary_before_inflight_tool_rows(self):
        tool = {"kind": "message", "role": "assistant", "text": "", "tools": [{"name": "lb"}]}
        snapshot = self.snapshot(self.old, tool) | {"state": "working"}
        self.assertEqual(orca_claim.preparation_prefix(snapshot), orca_claim.prefix(self.baseline))
        finished = self.snapshot(self.old, tool | {"text": "tool finished"}, self.started_entry)
        evidence = orca_claim.require_reply(
            finished, orca_claim.preparation_prefix(snapshot), self.session, self.started_entry["text"],
        )
        self.assertEqual(evidence["position"], 2)


    def test_sliding_windows_allow_claim_and_result_with_contiguous_overlap(self):
        history = [self.old | {"text": f"older-{i}"} for i in range(100)]
        def window(entries):
            return orca.transcript_snapshot({
                "orcaSessionId": "original", "limited": True, "state": "done",
                "source": "transcript", "entries": entries[-100:],
            }, self.session)

        operation = self.operation | {
            "claim": orca_claim.initial("instructions", self.challenge, window(history)),
        }
        claimed_window = window(history + [self.started_entry])
        started, body = self.accept(operation=operation, reply=claimed_window)
        self.assertEqual(body, "private instruction\r\n")

        later = history + [self.started_entry, self.old | {"text": "continue"}]
        prepared = window(later)
        self.assertEqual(orca_claim.continuation_offset(prepared, started["claim"]["started"]["prefix"]), 99)
        result = "finished"
        digest = sha256(result.encode()).hexdigest()
        started["claim"]["result_preparation"] = {
            "baseline": orca_claim.preparation_prefix(prepared), "sha256": digest,
            "challenge_sha256": sha256(self.challenge.encode()).hexdigest(),
        }
        result_entry = self.started_entry | {
            "text": orca_claim.marker(started, self.challenge, "result", digest),
        }
        completed = orca_claim.complete(
            self.run, started, self.session, self.challenge, window(later + [result_entry]), result,
        )
        self.assertEqual(orca_claim.status(completed), "result")

    def test_limited_window_rejects_lost_ambiguous_or_replayed_interval(self):
        a, b = self.old | {"text": "A"}, self.old | {"text": "B"}
        baseline = self.snapshot(a, b) | {"limited": True}
        proof = orca_claim.prefix(baseline)
        for entries in (
            [b, self.started_entry],
            [a, b, a, b, self.started_entry],
            [a, b, self.started_entry | {"role": "user"}],
        ):
            with self.subTest(entries=entries), self.assertRaises(LbError):
                orca_claim.require_reply(
                    self.snapshot(*entries) | {"limited": True}, proof,
                    self.session, self.started_entry["text"],
                )
        recorded = orca_claim.prefix(self.snapshot(a, self.started_entry) | {"limited": True})
        with self.assertRaisesRegex(LbError, "replayed"):
            orca_claim.require_reply(
                self.snapshot(a, self.started_entry, b) | {"limited": True}, recorded,
                self.session, self.started_entry["text"],
            )
