import unittest
from unittest.mock import Mock

from logbook_cli.document import LbError
from logbook_cli.services import guidance_seat as seat

TARGET = {
    "workspace_id": "w1",
    "tab_id": "w1:t2",
    "pane_id": "w1:p3",
    "terminal_id": "term-example",
}
CWD = "/example/worktree"
NATIVE = {"kind": "id", "value": "example-session", "source": "hook", "agent": "codex"}


def live(**fields):
    return TARGET | {"cwd": CWD, "agent": "codex", "agent_status": "idle"} | fields


class NativeEvidenceTests(unittest.TestCase):
    def test_34506_existing_id_with_complete_agent_record(self):
        self.assertEqual(
            seat.live_identity(
                live(), live(agent_session=NATIVE), TARGET, CWD, "codex"
            ),
            ("example-session", None),
        )

    def test_34507_path_only_with_matching_terminal(self):
        reference = NATIVE | {"kind": "path", "value": "/example/session.jsonl"}
        with self.assertRaises(LbError) as caught:
            seat.live_identity(
                live(), live(agent_session=reference), TARGET, CWD, "codex"
            )
        self.assertIn("result.agent.agent_session", caught.exception.message)
        self.assertNotIn("terminal_id", caught.exception.message)

    def test_missing_cwd_is_not_filled_from_pane(self):
        agent = live(agent_session=NATIVE)
        del agent["cwd"]
        with self.assertRaisesRegex(LbError, r"missing result\.agent\.cwd"):
            seat.live_identity(live(), agent, TARGET, CWD, "codex")

    def test_valid_id_does_not_mask_invalid_agent_reference(self):
        with self.assertRaisesRegex(LbError, r"invalid result\.agent\.agent_session"):
            seat.live_identity(
                live(agent_session=NATIVE),
                live(agent_session=NATIVE | {"kind": "path"}),
                TARGET,
                CWD,
                "codex",
            )

    def test_omitted_and_null_are_distinct(self):
        self.assertEqual(
            seat.live_identity(live(), live(agent_session=None), TARGET, CWD, "codex"),
            (
                None,
                "result.pane.agent_session omitted; result.agent.agent_session null",
            ),
        )

    def test_flat_id_conflict_names_both_paths(self):
        with self.assertRaisesRegex(
            LbError,
            r"conflicting native IDs at result\.pane\.agent_session, result\.agent\.session_id",
        ):
            seat.live_identity(
                live(agent_session=NATIVE),
                live(session_id="different-session"),
                TARGET,
                CWD,
                "codex",
            )

    def test_pane_only_receipt_has_no_ownership(self):
        with self.assertRaisesRegex(LbError, r"missing result\.tab"):
            seat.creation(
                {"result": {"root_pane": {"pane_id": TARGET["pane_id"]}}}, "w1"
            )

    def test_replaced_terminal_is_rejected(self):
        with self.assertRaisesRegex(LbError, r"mismatched result\.agent\.terminal_id"):
            seat.live_identity(
                live(), live(terminal_id="replacement"), TARGET, CWD, "codex"
            )


class ConfirmationTests(unittest.TestCase):
    marker = "READY-0123456789abcdef"

    def test_user_echo_and_draft_are_not_assistant_output(self):
        with self.assertRaisesRegex(LbError, "assistant confirmation missing"):
            seat.assistant_reply(
                "• Earlier reply",
                f"• Earlier reply\n› Reply with only {self.marker} on its own line\n› {self.marker}",
                self.marker,
            )

    def test_confirmation_from_previous_read_is_rejected(self):
        reply = f"• {self.marker}"
        with self.assertRaisesRegex(LbError, "already present"):
            seat.assistant_reply(reply, reply, self.marker)

    def test_assistant_restatement_is_preserved_with_the_marker(self):
        reply = f"› User request\n• Task and progress\n• Guidance and constraints\n  {self.marker}\n› "
        self.assertEqual(
            seat.assistant_reply("", reply, self.marker),
            f"Task and progress\nGuidance and constraints\n{self.marker}",
        )

    def test_neutral_marker_requires_its_own_assistant_line(self):
        with self.assertRaisesRegex(LbError, "assistant confirmation missing"):
            seat.assistant_reply(
                "", f"• Earlier reply\n{self.marker}", self.marker, neutral=True
            )
        self.assertEqual(
            seat.assistant_reply("", f"• {self.marker}", self.marker, neutral=True),
            self.marker,
        )

    def test_old_assistant_heading_does_not_attribute_new_marker(self):
        with self.assertRaisesRegex(LbError, "assistant confirmation missing"):
            seat.assistant_reply(
                "• Earlier reply", f"• Earlier reply\n{self.marker}", self.marker
            )


class EntryTests(unittest.TestCase):
    def test_focus_can_change_the_viewport_after_checked_input(self):
        guidance = seat.Seat.__new__(seat.Seat)
        start = {"workspace_id": "w1", "tab_id": "w1:t1", "pane_id": "w1:p1"}
        selected = {key: TARGET[key] for key in seat.LOCATION}
        evidence = Mock()
        guidance.inspect = evidence.inspect
        guidance.inspect.side_effect = [
            ("session", None, "before viewport", "checked-token"),
            ("session", None, "focused viewport", "new-token"),
        ]
        guidance.selection = evidence.selection
        guidance.selection.side_effect = [start, selected]
        guidance.call = evidence.call
        guidance.call.return_value = {"result": {}}
        self.assertEqual(
            guidance.enter(TARGET, CWD, "codex", "checked-token", "session", start),
            ("focused", selected, "focused viewport"),
        )
        self.assertEqual(
            [call[0] for call in evidence.mock_calls],
            ["inspect", "selection", "call", "inspect", "selection"],
        )
