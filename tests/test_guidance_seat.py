import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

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
        guidance.call.return_value = {
            "id": "cli:agent:focus",
            "result": {
                "type": "agent_info",
                "agent": live(
                    focused=True, agent_session=NATIVE | {"value": "session"}
                ),
            },
        }
        self.assertEqual(
            guidance.enter(TARGET, CWD, "codex", "checked-token", "session", start),
            ("focused", selected, "focused viewport"),
        )
        self.assertEqual(
            [call[0] for call in evidence.mock_calls],
            ["inspect", "selection", "call", "inspect", "selection"],
        )


class ReviewRegressions(unittest.TestCase):
    def test_indented_user_echo_is_not_an_assistant_block(self):
        marker = ConfirmationTests.marker
        echo = f"› User request\n  • echoed context\n  {marker}"
        with self.assertRaisesRegex(LbError, "assistant confirmation missing"):
            seat.assistant_reply("", echo, marker)
        self.assertEqual(
            seat.assistant_reply("", f"{echo}\n\n• Actual reply\n  {marker}", marker),
            f"Actual reply\n{marker}",
        )

    def test_empty_focus_receipt_is_not_success_even_when_selection_matches(self):
        guidance = seat.Seat.__new__(seat.Seat)
        start = {"workspace_id": "w1", "tab_id": "w1:t1", "pane_id": "w1:p1"}
        selected = {key: TARGET[key] for key in seat.LOCATION}
        guidance.inspect = Mock(return_value=("session", None, "viewport", "token"))
        guidance.selection = Mock(side_effect=[start, selected])
        guidance.call = Mock(return_value={"result": {}})
        with self.assertRaisesRegex(LbError, "Automatic entry unverified.*result.type"):
            guidance.enter(TARGET, CWD, "codex", "token", "session", start)

    def test_explicit_default_accepts_null_session_and_keeps_socket_constraint(self):
        environment = {f"HERDR_{key.upper()}": TARGET[key] for key in seat.LOCATION}
        environment["HERDR_SOCKET_PATH"] = "/example/default.sock"
        status = {
            "server": {
                "running": True,
                "compatible": True,
                "session": None,
                "socket": environment["HERDR_SOCKET_PATH"],
            }
        }
        with (
            patch.dict(os.environ, environment),
            patch.object(seat.Seat, "call", return_value=status),
            patch.object(seat.Seat, "get", return_value=TARGET),
        ):
            self.assertEqual(seat.Seat("default").session, "default")
            status["server"]["socket"] = "/example/other.sock"
            with self.assertRaisesRegex(LbError, "calling pane's socket"):
                seat.Seat("default")

    def test_conflicting_prompt_receipt_fields_cannot_be_masked_by_readback(self):
        marker = ConfirmationTests.marker
        changes = (
            ({"agent": "claude"}, "result.agent.agent"),
            ({"cwd": "/example/other"}, "result.agent.cwd"),
            (
                {"agent_session": NATIVE | {"value": "other"}},
                "result.agent.agent_session",
            ),
        )
        for different, path in changes:
            with self.subTest(path=path), TemporaryDirectory() as scratch:
                guidance = seat.Seat.__new__(seat.Seat)
                guidance.inspect = Mock(
                    return_value=(NATIVE["value"], None, "", "token")
                )
                guidance.call = Mock(
                    side_effect=[
                        "",
                        {
                            "result": {
                                "type": "agent_prompted",
                                "agent": live(**different),
                            }
                        },
                        f"• {marker}",
                    ]
                )
                with self.assertRaisesRegex(LbError, path):
                    guidance.turn(
                        TARGET,
                        CWD,
                        "codex",
                        "token",
                        NATIVE["value"],
                        "context",
                        1,
                        receipt_path=Path(scratch) / "receipt.json",
                    )

    def test_attempt_is_atomic_and_unknown_blocks_old_and_fresh_tokens(self):
        with TemporaryDirectory() as scratch:
            receipt = Path(scratch) / "receipt.json"
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                with seat.prompt_attempt(receipt, "old-token", neutral=True):
                    with self.assertRaisesRegex(LbError, "Read back"):
                        with seat.prompt_attempt(receipt, "old-token", neutral=True):
                            self.fail("concurrent attempt admitted")
                    raise RuntimeError("timed out")
            for token in ("old-token", "fresh-token"):
                with self.assertRaisesRegex(LbError, "Read back"):
                    with seat.prompt_attempt(receipt, token, neutral=False):
                        self.fail("unresolved attempt admitted")

    def test_confirmed_neutral_allows_fresh_context_and_consumes_old_token(self):
        with TemporaryDirectory() as scratch:
            receipt = Path(scratch) / "receipt.json"
            with seat.prompt_attempt(receipt, "neutral-token", neutral=True):
                pass
            with seat.prompt_attempt(receipt, "context-token", neutral=False):
                pass
            with self.assertRaisesRegex(LbError, "Read back"):
                with seat.prompt_attempt(receipt, "context-token", neutral=False):
                    self.fail("confirmed token replay admitted")

    def test_default_session_is_passed_to_native_cli_explicitly(self):
        with (
            patch.dict(os.environ, {"HERDR_ENV": "1"}),
            patch.object(
                seat.herdr.subprocess,
                "run",
                return_value=Mock(returncode=0, stdout="{}"),
            ) as run,
        ):
            guidance = seat.Seat.__new__(seat.Seat)
            guidance.session = "default"
            guidance.call("status", "--json")
        self.assertEqual(
            run.call_args.args[0], ["herdr", "--session", "default", "status", "--json"]
        )

    def test_timed_out_prompt_with_unchanged_input_cannot_replay(self):
        with TemporaryDirectory() as scratch:
            receipt = Path(scratch) / "receipt.json"
            guidance = seat.Seat.__new__(seat.Seat)
            guidance.inspect = Mock(return_value=(None, "ID omitted", "", "token"))
            guidance.call = Mock(side_effect=["", LbError("timeout", 4)])
            with self.assertRaisesRegex(LbError, "timeout.*Read back"):
                guidance.turn(
                    TARGET, CWD, "codex", "token", None, None, 1, receipt_path=receipt
                )
            with self.assertRaisesRegex(LbError, "Unresolved.*Read back"):
                guidance.turn(
                    TARGET, CWD, "codex", "token", None, None, 1, receipt_path=receipt
                )
            self.assertEqual(guidance.call.call_count, 2)

    def test_neutral_receipt_id_must_match_readback_and_preserves_confirmation(self):
        with TemporaryDirectory() as scratch:
            marker = ConfirmationTests.marker
            guidance = seat.Seat.__new__(seat.Seat)
            guidance.inspect = Mock(
                side_effect=[
                    (None, "ID omitted", "", "token"),
                    (NATIVE["value"], None, "", "next-token"),
                ]
            )
            guidance.call = Mock(
                side_effect=[
                    "",
                    {
                        "result": {
                            "type": "agent_prompted",
                            "agent": live(session_id="other"),
                        }
                    },
                    f"• {marker}",
                ]
            )
            with (
                patch.object(
                    seat.secrets,
                    "token_hex",
                    return_value=marker.removeprefix("READY-"),
                ),
                self.assertRaisesRegex(
                    LbError,
                    r"Assistant confirmation matched .*mismatched result\.agent\.session_id",
                ),
            ):
                guidance.turn(
                    TARGET,
                    CWD,
                    "codex",
                    "token",
                    None,
                    None,
                    1,
                    receipt_path=Path(scratch) / "receipt.json",
                )

    def test_focused_receipt_refers_to_different_native_session(self):
        guidance = seat.Seat.__new__(seat.Seat)
        start = {"workspace_id": "w1", "tab_id": "w1:t1", "pane_id": "w1:p1"}
        selected = {key: TARGET[key] for key in seat.LOCATION}
        guidance.inspect = Mock(return_value=("session", None, "viewport", "token"))
        guidance.selection = Mock(side_effect=[start, selected])
        guidance.call = Mock(
            return_value={
                "result": {"type": "agent_focused", "agent": live(session_id="other")}
            }
        )
        with self.assertRaisesRegex(
            LbError, r"Automatic entry unverified.*result\.agent\.session_id"
        ):
            guidance.enter(TARGET, CWD, "codex", "token", "session", start)
