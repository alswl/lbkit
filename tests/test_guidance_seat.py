import json
import multiprocessing
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from logbook_cli.document import LbError
from logbook_cli.services import guidance_seat as seat

TARGET = {
    "workspace_id": "w1",
    "tab_id": "w1:t2",
    "pane_id": "w1:p3",
    "terminal_id": "term-example",
}
SOCKET = "/example/herdr.sock"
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


def compete(database, directory, receipt, barrier, result, release):
    os.chdir(directory)
    receipt_path = Path(receipt)
    target = seat.creation(
        json.loads(receipt_path.read_bytes()), TARGET["workspace_id"]
    )
    with patch.object(seat, "attempt_database", return_value=database):
        try:
            with seat.prompt_attempt(
                SOCKET, target, receipt_path, True, lambda _: barrier.wait(10)
            ):
                result.put("claimed")
                release.wait(15)
                os._exit(0)
        except LbError as exc:
            result.put(exc.message)


class AttemptStorageTests(unittest.TestCase):
    def test_registry_uses_private_canonical_account_home(self):
        with TemporaryDirectory() as scratch:
            home = Path(scratch).resolve()
            with (
                patch.object(
                    seat.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=scratch)
                ),
                patch.object(seat, "machine_id", return_value="a" * 64),
                patch.dict(
                    os.environ,
                    {
                        "HOME": str(home / "ignored"),
                        "XDG_STATE_HOME": str(home / "also-ignored"),
                    },
                ),
            ):
                with seat.prompt_attempt(SOCKET, TARGET, home / "receipt", True):
                    pass
                database = seat.attempt_database()
                self.assertEqual(
                    database.parent, home / ".local/state/lbkit/guidance-seat"
                )
                self.assertEqual(database.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual(database.stat().st_mode & 0o777, 0o600)

    def test_state_path_refuses_symlinked_ancestor_and_exposed_leaf(self):
        with TemporaryDirectory() as scratch:
            home = Path(scratch).resolve()
            alternate = home / "alternate"
            alternate.mkdir()
            local = home / ".local"
            with patch.object(
                seat.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=scratch)
            ):
                local.symlink_to(alternate, target_is_directory=True)
                with self.assertRaisesRegex(LbError, "owner-private"):
                    seat.attempt_database()
                self.assertEqual(list(alternate.iterdir()), [])
                local.unlink()
                leaf = local / "state/lbkit/guidance-seat"
                leaf.mkdir(parents=True, mode=0o755)
                with self.assertRaisesRegex(LbError, "owner-private"):
                    seat.attempt_database()


class LegacyTranscriptTests(unittest.TestCase):
    def test_neutral_requires_exact_unconfirmed_user_message(self):
        text = "Reply with only READY-0123456789abcdef on its own line, then wait."
        self.assertTrue(seat.has_legacy_prompt(f"› {text}\n• Ready", False))
        self.assertFalse(seat.has_legacy_prompt(f"› {text}\n• Ready", True))
        self.assertFalse(seat.has_legacy_prompt(f"› Explain: {text}", False))
        self.assertFalse(seat.has_legacy_prompt(f"› Explain\n• {text}", False))

    def test_context_requires_full_user_footer(self):
        text = (
            "Wait for the operator before doing work. Briefly restate the task, "
            "progress, matters for guidance, and constraints. "
            "Print READY-0123456789abcdef on its own line."
        )
        self.assertTrue(seat.has_legacy_prompt(f"❯ Draft\n\n{text}\n⏺ Reply", True))
        self.assertFalse(seat.has_legacy_prompt(f"❯ Draft\n⏺ Example\n\n{text}", False))
        self.assertFalse(
            seat.has_legacy_prompt(
                "❯ Example: Print READY-0123456789abcdef on its own line.", False
            )
        )


class ReviewRegressions(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(TemporaryDirectory())
        self.scratch = Path(scratch)
        self.enterContext(
            patch.object(
                seat, "attempt_database", return_value=self.scratch / "attempts.db"
            )
        )

    def test_processes_compete_across_directories_and_receipt_copies(self):
        ctx = multiprocessing.get_context("spawn")
        barrier, result, release = ctx.Barrier(2), ctx.Queue(), ctx.Event()
        self.addCleanup(result.close)
        children = []
        for name in ("first", "second"):
            directory = self.scratch / name
            directory.mkdir()
            receipt = directory / (name + ".json")
            receipt.write_text(
                json.dumps(
                    {
                        "result": {
                            "tab": {"tab_id": TARGET["tab_id"]},
                            "root_pane": TARGET,
                        }
                    }
                )
            )
            worker = ctx.Process(
                target=compete,
                args=(
                    self.scratch / "attempts.db",
                    directory,
                    receipt.name,
                    barrier,
                    result,
                    release,
                ),
            )
            worker.start()
            children.append(worker)
        try:
            outcomes = [result.get(timeout=15), result.get(timeout=15)]
            self.assertEqual(outcomes.count("claimed"), 1)
            self.assertTrue(
                any("Unresolved guidance attempt" in item for item in outcomes)
            )
        finally:
            release.set()
            for worker in children:
                worker.join(5)
                if worker.is_alive():
                    worker.terminate()
                    worker.join()
        self.assertEqual([worker.exitcode for worker in children], [0, 0])
        with self.assertRaisesRegex(LbError, "Unresolved.*Read back"):
            with seat.prompt_attempt(SOCKET, TARGET, self.scratch / "new-copy", False):
                self.fail("crashed attempt was forgotten")

    def test_timeout_is_scoped_to_socket_and_creation_target(self):
        receipt = self.scratch / "original"
        with self.assertRaises(RuntimeError):
            with seat.prompt_attempt(SOCKET, TARGET, receipt, True):
                raise RuntimeError("timed out")
        copy = self.scratch / "copy"
        with self.assertRaisesRegex(LbError, "Unresolved.*Read back"):
            with seat.prompt_attempt(SOCKET, TARGET, copy, False):
                self.fail("unresolved neutral allowed context")
        for socket, target in (
            (SOCKET, TARGET | {"terminal_id": "other-terminal"}),
            ("/example/other.sock", TARGET),
        ):
            with seat.prompt_attempt(socket, target, copy, False):
                pass

    def test_incomplete_legacy_record_persists_across_copies_after_discovery(self):
        original = self.scratch / "original"
        journal = original.with_suffix(".attempts")
        journal.write_text("attempted neutral token -\n")
        journal.chmod(0o600)
        for receipt in (original, self.scratch / "copy"):
            with self.assertRaisesRegex(LbError, "Unresolved.*Read back"):
                with seat.prompt_attempt(SOCKET, TARGET, receipt, False):
                    self.fail("legacy hold ignored")

    def test_confirmed_legacy_neutral_permits_context(self):
        original = self.scratch / "original"
        journal = original.with_suffix(".attempts")
        journal.write_text("attempted neutral token -\nconfirmed neutral token -\n")
        journal.chmod(0o600)
        with seat.prompt_attempt(
            SOCKET, TARGET, original, False, lambda neutral: neutral
        ) as prior:
            self.assertTrue(prior)

    def test_challenge_cannot_be_confirmed_by_multiline_echo_or_old_code(self):
        for context in (
            None,
            "Fictional exhibit\n• Old code below\n" + ConfirmationTests.marker,
        ):
            with self.subTest(context=context):
                message, code = seat.challenge(context)
                self.assertNotIn(code, message)
                draft = "› " + message.replace("\n", "\n• ")
                for after in (
                    draft,
                    f"{draft}\n• {ConfirmationTests.marker}",
                    f"{draft}\n• wrong-code",
                ):
                    with self.assertRaisesRegex(
                        LbError, "assistant confirmation missing"
                    ):
                        seat.assistant_reply("", after, code, neutral=context is None)
                self.assertIn(
                    code,
                    seat.assistant_reply(
                        "", draft + f"\n• {code}\n› ", code, neutral=context is None
                    ),
                )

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
            with (
                self.subTest(path=path),
                TemporaryDirectory() as scratch,
                patch.object(
                    seat, "attempt_database", return_value=Path(scratch) / "attempts.db"
                ),
            ):
                guidance = seat.Seat.__new__(seat.Seat)
                guidance.socket = SOCKET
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

    def test_confirmed_neutral_allows_context_once_across_receipts(self):
        original, copy = self.scratch / "original", self.scratch / "copy"
        with seat.prompt_attempt(SOCKET, TARGET, original, True):
            pass
        with self.assertRaisesRegex(LbError, "already submitted"):
            with seat.prompt_attempt(SOCKET, TARGET, copy, True):
                self.fail("confirmed neutral replay admitted")
        with seat.prompt_attempt(SOCKET, TARGET, copy, False):
            pass
        with self.assertRaisesRegex(LbError, "already submitted"):
            with seat.prompt_attempt(SOCKET, TARGET, original, False):
                self.fail("confirmed context replay admitted")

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

    def test_timed_out_turn_leaves_unresolved_claim(self):
        receipt = self.scratch / "receipt.json"
        guidance = seat.Seat.__new__(seat.Seat)
        guidance.socket = SOCKET
        guidance.inspect = Mock(return_value=(None, "ID omitted", "", "token"))
        guidance.call = Mock(side_effect=["", LbError("timeout", 4)])
        with self.assertRaisesRegex(LbError, "timeout.*Read back"):
            guidance.turn(
                TARGET, CWD, "codex", "token", None, None, 1, receipt_path=receipt
            )
        with self.assertRaisesRegex(LbError, "Unresolved.*Read back"):
            with seat.prompt_attempt(SOCKET, TARGET, self.scratch / "copy.json", True):
                self.fail("timeout did not preserve the claim")
        self.assertEqual(guidance.call.call_count, 2)

    def test_neutral_turn_returns_new_identity_and_token_without_context(self):
        guidance = seat.Seat.__new__(seat.Seat)
        guidance.socket = SOCKET
        code = "b" * 16 + "a" * 16
        guidance.inspect = Mock(
            side_effect=[
                (None, "ID omitted", "", "checked"),
                (NATIVE["value"], None, "usable input", "context-token"),
            ]
        )
        guidance.call = Mock(
            side_effect=[
                "",
                {
                    "result": {
                        "type": "agent_prompted",
                        "agent": live(agent_session=NATIVE),
                    }
                },
                f"• {code}",
            ]
        )
        with patch.object(seat.secrets, "token_hex", side_effect=["a" * 16, "b" * 16]):
            result = guidance.turn(
                TARGET,
                CWD,
                "codex",
                "checked",
                None,
                None,
                1,
                receipt_path=self.scratch / "receipt.json",
            )
        self.assertEqual(
            result,
            (NATIVE["value"], "ID omitted", code, "usable input", "context-token"),
        )
        sent = guidance.call.call_args_list[1].args[3]
        self.assertEqual(
            sent,
            (
                f"Fragment A: [{'a' * 16}]. Fragment B: [{'b' * 16}]. "
                "Join B followed by A, without brackets or spaces. "
                "Reply with only the joined code, then wait."
            ),
        )

    def test_existing_id_context_accepts_ordinary_assistant_example(self):
        guidance = seat.Seat.__new__(seat.Seat)
        guidance.socket = SOCKET
        before = "• Example: Print READY-0123456789abcdef on its own line"
        code = "b" * 16 + "a" * 16
        reply = f"Exhibit acknowledgment\n{code}"
        guidance.inspect = Mock(
            side_effect=[
                (NATIVE["value"], None, "", "checked"),
                (NATIVE["value"], None, "usable input", "entry-token"),
            ]
        )
        guidance.call = Mock(
            side_effect=[
                before,
                {
                    "result": {
                        "type": "agent_prompted",
                        "agent": live(agent_session=NATIVE),
                    }
                },
                f"{before}\n› Exhibit draft\n• Exhibit acknowledgment\n  {code}",
            ]
        )
        with patch.object(seat.secrets, "token_hex", side_effect=["a" * 16, "b" * 16]):
            result = guidance.turn(
                TARGET,
                CWD,
                "codex",
                "checked",
                NATIVE["value"],
                "Exhibit draft",
                1,
                receipt_path=self.scratch / "receipt.json",
            )
        self.assertEqual(
            result, (NATIVE["value"], None, reply, "usable input", "entry-token")
        )
        sent = guidance.call.call_args_list[1].args[3]
        self.assertIn("Exhibit draft", sent)
        self.assertNotIn(code, sent)

    def test_context_refuses_actual_legacy_user_prompt_before_send(self):
        guidance = seat.Seat.__new__(seat.Seat)
        guidance.socket = SOCKET
        guidance.call = Mock(
            return_value=(
                "› Exhibit draft\n\n"
                "  Wait for the operator before doing work. Briefly restate the task, "
                "progress, matters for guidance, and constraints. "
                "Print READY-0123456789abcdef on its own line.\n"
                "• Earlier acknowledgment\n› "
            )
        )
        with self.assertRaisesRegex(
            LbError, "Prior guidance attempt visible.*Read back"
        ):
            guidance.turn(
                TARGET,
                CWD,
                "codex",
                "checked",
                NATIVE["value"],
                "Exhibit draft",
                1,
                receipt_path=self.scratch / "copy.json",
            )
        guidance.call.assert_called_once_with(
            "agent", "read", TARGET["pane_id"], "--source", "recent-unwrapped", raw=True
        )

    def test_neutral_receipt_id_must_match_readback_and_preserves_confirmation(self):
        with TemporaryDirectory() as scratch:
            marker = ConfirmationTests.marker
            guidance = seat.Seat.__new__(seat.Seat)
            guidance.socket = SOCKET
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
                    seat,
                    "challenge",
                    return_value=("challenge fragments", marker),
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
