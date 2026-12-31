import tempfile
import unittest
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from logbook_cli.document import LbError
from logbook_cli.services import orca_claim, orca_resume


class OrcaResumeTest(unittest.TestCase):
    session = "orca_session_id:original"
    exact = "lb-orca started message challenge"

    def setUp(self):
        self.first = {"kind": "message", "role": "user", "text": "bootstrap"}
        self.answer = {"kind": "message", "role": "assistant", "text": self.exact}
        self.baseline = orca_claim.prefix({"entries": [self.first]})
        self.ticket = {
            "kind": "started", "reply_sha256": sha256(self.exact.encode()).hexdigest(),
            "prepared": {"baseline": self.baseline},
        }
        self.snapshot = {"session_id": self.session, "state": "done",
                         "entries": [self.first, self.answer]}

    def test_wake_requires_original_completed_new_assistant_reply(self):
        match = orca_resume.matching_reply
        self.assertTrue(match(self.snapshot, self.ticket, self.session))
        for bad in (
            self.snapshot | {"state": "working"},
            self.snapshot | {"session_id": "orca_session_id:replacement"},
            self.snapshot | {"entries": [self.first]},
            self.snapshot | {"entries": [self.first, self.answer | {"role": "user"}]},
            self.snapshot | {"entries": [self.first, self.answer, self.answer]},
        ):
            self.assertFalse(match(bad, self.ticket, self.session))

    def test_wake_matches_assistant_after_tool_row_without_text(self):
        tool = {"kind": "tool", "name": "shell", "state": "done"}
        snapshot = self.snapshot | {"entries": [self.first, tool, self.answer]}
        self.assertTrue(orca_resume.matching_reply(snapshot, self.ticket, self.session))
        tool_prefix = orca_claim.prefix({"entries": [self.first, tool]})
        ticket = self.ticket | {"prepared": {"baseline": tool_prefix}}
        self.assertFalse(orca_resume.matching_reply(self.snapshot, ticket, self.session))

    def test_result_wake_uses_its_separate_prefix_and_digest(self):
        result = self.answer | {"text": "lb-orca result message different challenge"}
        ticket = {
            "kind": "result", "reply_sha256": sha256(result["text"].encode()).hexdigest(),
            "prepared": {"result_preparation": {"baseline": orca_claim.prefix(self.snapshot)}},
        }
        self.assertFalse(orca_resume.matching_reply(self.snapshot, ticket, self.session))
        later = self.snapshot | {"entries": [self.first, self.answer, result]}
        self.assertTrue(orca_resume.matching_reply(later, ticket, self.session))

    def test_unknown_wake_attempt_is_not_sent_again(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            doc = SimpleNamespace(root=directory, path=directory / "log.md")
            binding = {"session_id": self.session}
            with (
                patch.object(orca_resume.run_ownership, "transport_fence", return_value=nullcontext()),
                patch.object(orca_resume.unified, "writer", return_value=nullcontext()),
                patch.object(orca_resume.unified, "locate", return_value=(None, {})),
                patch.object(orca_resume, "current", return_value=binding),
                patch.object(orca_resume.orca, "inspect"),
                patch.object(orca_resume.orca, "transcript", return_value=self.snapshot),
                patch.object(orca_resume.orca, "notification", side_effect=LbError("unknown", 4)) as send,
            ):
                with self.assertRaisesRegex(LbError, "unknown"):
                    orca_resume.wake(doc, directory, self.ticket, "notice", "/orca", binding)
                self.assertTrue((directory / "resume-started").is_dir())
                orca_resume.wake(doc, directory, self.ticket, "notice", "/orca", binding)
                send.assert_called_once()
