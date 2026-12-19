"""Native protocol units with transport and Herdr replaced by test doubles."""

import io
import unittest
from unittest.mock import Mock, patch

from logbook_cli.document import LbError
from logbook_cli.services.native_codex import PaneReporter, Session, receive_message

CWD = "/example/worktree"
THREAD = "00000000-0000-4000-8000-000000000001"
SECOND = "00000000-0000-4000-8000-000000000002"


def started(request_id, thread=THREAD, cwd=CWD):
    return {"id": request_id, "result": {"thread": {"id": thread, "cwd": cwd}}}


def turn(thread=THREAD):
    return {"id": 11, "method": "turn/start", "params": {"threadId": thread}}


class NativeSessionTests(unittest.TestCase):
    def setUp(self):
        self.report = Mock()
        self.session = Session(CWD, self.report)

    def open(self, request_id, thread=THREAD):
        sent = self.session.request(
            {"id": request_id, "method": "thread/start", "params": {"cwd": None}}
        )
        self.assertEqual(sent["params"]["cwd"], CWD)
        self.assertEqual(sent["params"]["sandbox"], "danger-full-access")
        self.session.response(started(request_id, thread))

    def test_selects_only_an_observed_native_thread_and_then_pins_it(self):
        self.open(1)
        self.open(2, SECOND)
        self.report.assert_not_called()
        selected = self.session.request(turn(SECOND))
        self.report.assert_called_once_with(SECOND)
        self.assertEqual(
            selected["params"]["sandboxPolicy"], {"type": "dangerFullAccess"}
        )
        self.session.request(turn(SECOND))
        self.report.assert_called_once()
        with self.assertRaisesRegex(LbError, "verified native"):
            self.session.request(turn(THREAD))

    def test_does_not_accept_unsolicited_or_mismatched_thread_evidence(self):
        self.session.response(started(3))
        with self.assertRaisesRegex(LbError, "verified native"):
            self.session.request(turn())
        self.session.request({"id": 4, "method": "thread/start"})
        with self.assertRaisesRegex(LbError, "does not match"):
            self.session.response(started(4, cwd="/example/foreign"))
        self.report.assert_not_called()

    def test_rejects_forged_invalid_native_id_and_stale_closed_thread(self):
        self.session.request({"id": 1, "method": "thread/start"})
        with self.assertRaisesRegex(LbError, "native thread ID"):
            self.session.response(started(1, thread="self-reported"))
        self.open(2)
        self.session.request(turn())
        with self.assertRaisesRegex(LbError, "no longer live"):
            self.session.response(
                {"method": "thread/closed", "params": {"threadId": THREAD}}
            )

    def test_same_thread_resume_is_allowed_but_switches_are_not(self):
        self.open(1)
        self.session.request(turn())
        self.session.request(
            {"method": "thread/resume", "id": 12, "params": {"threadId": THREAD}}
        )
        self.session.response(started(12))
        with self.assertRaisesRegex(LbError, "different native"):
            self.session.request(
                {"method": "thread/resume", "id": 13, "params": {"threadId": SECOND}}
            )
        self.report.assert_called_once_with(THREAD)


class NativeTransportTests(unittest.TestCase):
    def test_reads_masked_fragmented_message(self):
        mask = b"abcd"

        def frame(flags, text):
            return (
                bytes((flags, 128 + len(text)))
                + mask
                + bytes(value ^ mask[index % 4] for index, value in enumerate(text))
            )

        source = io.BytesIO(frame(1, b'{"ok"') + frame(128, b":true}"))
        self.assertEqual(receive_message(source, Mock()), b'{"ok":true}')

    def test_rejects_unmasked_client(self):
        with self.assertRaisesRegex(LbError, "Invalid Codex WebSocket frame"):
            receive_message(io.BytesIO(b"\x81\x02{}"), Mock())

    def test_clear_preserves_a_different_current_reference(self):
        reporter = PaneReporter("fixture", "pane", "/example/socket", "terminal")
        with (
            patch.object(reporter, "session", return_value=SECOND),
            patch.object(reporter, "report") as send,
        ):
            reporter.clear(THREAD)
        send.assert_not_called()

    def test_native_pane_replacement_refuses_registration(self):
        reporter = PaneReporter("fixture", "pane", "/example/socket", "terminal")
        response = {
            "result": {"pane": {"pane_id": "pane", "terminal_id": "replacement"}}
        }
        with (
            patch("logbook_cli.adapters.herdr.invoke", return_value=response),
            self.assertRaisesRegex(LbError, "terminal changed"),
        ):
            reporter.report(THREAD)
