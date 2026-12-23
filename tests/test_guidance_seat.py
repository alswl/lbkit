import json
import multiprocessing
import os
import subprocess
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


def compete(root, directory, receipt, barrier, result, release):
    os.chdir(directory)
    receipt_path = Path(receipt)
    target = seat.creation(
        json.loads(receipt_path.read_bytes()), TARGET["workspace_id"]
    )
    with patch.object(seat, "machine_id", return_value="example-machine"):
        barrier.wait(10)
        try:
            with seat.prompt_attempt(root, SOCKET, target, receipt_path, True):
                result.put("claimed")
                release.wait(15)
                os._exit(0)
        except LbError as exc:
            result.put(exc.message)


class AttemptStorageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.anchor = self.root / ".lbkit"
        self.anchor.mkdir(mode=0o700)
        self.directory = self.anchor / "lbkit-guidance-seat"
        self.enterContext(
            patch.object(seat, "machine_id", return_value="example-machine")
        )

    def test_non_git_state_is_private_and_ignores_git_environment(self):
        with patch.dict(os.environ, {"GIT_DIR": "/example/unrelated"}):
            with seat.prompt_attempt(
                self.root, SOCKET, TARGET, self.root / "receipt", True
            ):
                pass
        (record,) = self.directory.iterdir()
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.anchor.iterdir()), [self.directory])

    def test_state_path_refuses_symlinks_and_hardlinks(self):
        receipt = self.root / "receipt"
        self.directory.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(LbError, "owner-private"):
            with seat.prompt_attempt(self.root, SOCKET, TARGET, receipt, True):
                self.fail("symlinked state directory accepted")
        self.directory.unlink()
        with seat.prompt_attempt(self.root, SOCKET, TARGET, receipt, True):
            pass
        (record,) = self.directory.iterdir()
        outside = self.root / "outside"
        os.link(record, outside)
        with self.assertRaisesRegex(LbError, "Invalid guidance attempt record"):
            seat.retire_attempt(self.root, SOCKET, TARGET, self.fail, True)
        self.assertEqual(record.read_bytes(), outside.read_bytes())

    def test_retirement_preserves_live_terminal_and_prunes_only_its_record(self):
        receipt = self.root / "receipt"
        guidance = seat.Seat.__new__(seat.Seat)
        guidance.socket = SOCKET
        guidance.caller = "w1:p1"
        guidance.caller_identity = TARGET | {
            "pane_id": guidance.caller,
            "terminal_id": "calling-terminal",
        }
        live_panes = [guidance.caller_identity, TARGET]
        inventory = {"type": "pane_list", "panes": live_panes}
        guidance.call = Mock(return_value={"id": "cli:pane:list", "result": inventory})
        other = TARGET | {"terminal_id": "other-terminal"}
        for target in (TARGET, other):
            with seat.prompt_attempt(self.root, SOCKET, target, receipt, False):
                pass
        with self.assertRaisesRegex(LbError, "still present"):
            guidance.retire(self.root, TARGET, False)
        with self.assertRaisesRegex(LbError, "already submitted"):
            with seat.prompt_attempt(
                self.root, SOCKET, TARGET, self.root / "copy", False
            ):
                self.fail("active terminal became eligible again")
        live_panes.pop()
        for response in (
            {"result": {"snapshot": {"panes": live_panes, "truncated": True}}},
            {"id": "cli:pane:list", "result": inventory | {"truncated": True}},
            {
                "id": "cli:pane:list",
                "result": inventory
                | {
                    "panes": [
                        guidance.caller_identity | {"terminal_id": "different-caller"}
                    ]
                },
            },
            {
                "id": "cli:pane:list",
                "result": inventory
                | {"panes": [*live_panes, TARGET | {"terminal_id": "replacement"}]},
            },
            {
                "id": "cli:pane:list",
                "result": inventory
                | {
                    "panes": [
                        *live_panes,
                        TARGET
                        | {"workspace_id": "w2", "tab_id": "w2:t1", "pane_id": "w2:p1"},
                    ]
                },
            },
        ):
            with self.subTest(response=response):
                guidance.call.return_value = response
                with self.assertRaises(LbError):
                    guidance.retire(self.root, TARGET, False)
                self.assertEqual(len(list(self.directory.iterdir())), 2)
        guidance.call.return_value = {"id": "cli:pane:list", "result": inventory}
        self.assertTrue(guidance.retire(self.root, TARGET, False))
        self.assertEqual(len(list(self.directory.iterdir())), 1)
        self.assertTrue(guidance.retire(self.root, other, False))
        self.assertFalse(self.directory.exists())
        self.assertFalse(guidance.retire(self.root, TARGET, False))
        self.assertEqual(list(self.anchor.iterdir()), [])

        # Even a copied receipt with the old token must pass live identity again.
        guidance.inspect = Mock(side_effect=LbError("terminal no longer matches", 4))
        guidance.call.return_value = ""
        guidance.call.reset_mock()
        with self.assertRaisesRegex(LbError, "terminal no longer matches"):
            guidance.turn(
                TARGET,
                CWD,
                "codex",
                "old-token",
                NATIVE["value"],
                "context",
                1,
                root=self.root,
                receipt_path=self.root / "copy",
            )
        self.assertEqual(
            [call.args[:2] for call in guidance.call.call_args_list],
            [("agent", "read")],
        )
        self.assertFalse(self.directory.exists())

    def test_unresolved_and_incomplete_inventory_require_reconciliation(self):
        with self.assertRaises(RuntimeError):
            with seat.prompt_attempt(
                self.root, SOCKET, TARGET, self.root / "receipt", True
            ):
                raise RuntimeError("interrupted")
        guidance = seat.Seat.__new__(seat.Seat)
        guidance.socket = SOCKET
        guidance.caller = "w1:p1"
        guidance.caller_identity = TARGET | {
            "pane_id": guidance.caller,
            "terminal_id": "calling-terminal",
        }
        inventory = {
            "type": "pane_list",
            "panes": [
                {
                    key: value
                    for key, value in guidance.caller_identity.items()
                    if key != "terminal_id"
                }
            ],
        }
        guidance.call = Mock(return_value={"id": "cli:pane:list", "result": inventory})
        with self.assertRaisesRegex(LbError, "Reconcile"):
            guidance.retire(self.root, TARGET, False)
        guidance.call.assert_not_called()
        with self.assertRaisesRegex(LbError, "terminal_id"):
            guidance.retire(self.root, TARGET, True)
        self.assertTrue(self.directory.exists())
        inventory["panes"][0] = guidance.caller_identity
        self.assertTrue(guidance.retire(self.root, TARGET, True))
        self.assertFalse(self.directory.exists())

    def test_retirement_preserves_duplicate_keys_in_record_and_staging(self):
        with seat.prompt_attempt(
            self.root, SOCKET, TARGET, self.root / "receipt", False
        ):
            pass
        (record,) = self.directory.iterdir()
        original = record.read_bytes()
        damaged = original.replace(
            b'"context": true', b'"context": false, "context": true'
        )
        self.assertNotEqual(original, damaged)
        for candidate in (record, record.with_suffix(".tmp")):
            with self.subTest(candidate=candidate.suffix):
                candidate.write_bytes(damaged)
                candidate.chmod(0o600)
                verify = Mock()
                with self.assertRaisesRegex(LbError, "duplicate JSON key"):
                    seat.retire_attempt(self.root, SOCKET, TARGET, verify, True)
                verify.assert_not_called()
                self.assertEqual(candidate.read_bytes(), damaged)
                if candidate != record:
                    self.assertEqual(record.read_bytes(), original)
                record.write_bytes(original)

    def test_staged_record_refuses_send_and_requires_verified_retirement(self):
        receipt = self.root / "receipt"
        with seat.prompt_attempt(self.root, SOCKET, TARGET, receipt, False):
            pass
        (record,) = self.directory.iterdir()
        staging = record.rename(record.with_suffix(".tmp"))
        with self.assertRaisesRegex(LbError, "Interrupted guidance record"):
            with seat.prompt_attempt(self.root, SOCKET, TARGET, receipt, True):
                self.fail("staging file did not block a send")
        with self.assertRaisesRegex(LbError, "Reconcile"):
            seat.retire_attempt(self.root, SOCKET, TARGET, self.fail, False)
        verify = Mock()
        self.assertTrue(seat.retire_attempt(self.root, SOCKET, TARGET, verify, True))
        verify.assert_called_once()
        self.assertFalse(staging.exists())
        self.assertFalse(self.directory.exists())

        # A process can exit after unlinking the record and before pruning.
        self.directory.mkdir(mode=0o700)
        self.assertFalse(seat.retire_attempt(self.root, SOCKET, TARGET, verify, True))
        self.assertFalse(self.directory.exists())

    def test_turn_sweeps_only_verified_closed_claims_and_preserves_normal_result(self):
        guidance = seat.Seat.__new__(seat.Seat)
        guidance.socket = SOCKET
        guidance.caller = "w1:p1"
        guidance.workspace = "w1"
        guidance.caller_identity = TARGET | {
            "pane_id": guidance.caller,
            "terminal_id": "calling-terminal",
        }
        other_workspace = {
            "workspace_id": "w2",
            "tab_id": "w2:t1",
            "pane_id": "w2:p1",
            "terminal_id": "foreign",
        }
        receipt = self.root / "receipt"
        old_records = {}
        for index, label in enumerate(
            (
                "closed",
                "live",
                "moved",
                "pending",
                "staged",
                "linked",
                "malformed",
                "other-socket",
                "foreign",
            ),
            4,
        ):
            old = TARGET | {"pane_id": f"w1:p{index}", "terminal_id": label}
            socket = "/example/other.sock" if label == "other-socket" else SOCKET
            if label == "foreign":
                old = other_workspace
            with seat.prompt_attempt(self.root, socket, old, receipt, False):
                pass
            with seat.attempt_lock(self.root, socket, old) as (path, key):
                old_records[label] = path
                if label == "pending":
                    seat.write_attempt(path, key, {"context": False})
                if label == "staged":
                    path.with_suffix(".tmp").symlink_to(path)
                if label == "linked":
                    os.link(path, self.root / "hardlink")
                if label == "malformed":
                    path.write_text('{"unchecked": true}')
            if label == "live":
                live_pane = old
        moved = other_workspace | {"pane_id": "w2:p2", "terminal_id": "moved"}
        snapshot = {
            "id": "cli:pane:list",
            "result": {
                "type": "pane_list",
                "panes": [guidance.caller_identity, TARGET, live_pane, moved],
            },
        }
        marker = "b" * 16 + "a" * 16
        guidance.inspect = Mock(return_value=(NATIVE["value"], None, "", "token"))
        guidance.call = Mock(
            side_effect=[
                "",
                {
                    "result": {
                        "type": "agent_prompted",
                        "agent": live(agent_session=NATIVE),
                    }
                },
                f"• Handoff confirmed\n  {marker}",
                snapshot,
            ]
        )
        with patch.object(seat.secrets, "token_hex", side_effect=["a" * 16, "b" * 16]):
            result = guidance.turn(
                TARGET,
                CWD,
                "codex",
                "token",
                NATIVE["value"],
                "context",
                1,
                root=self.root,
                receipt_path=receipt,
            )
        self.assertEqual(result[2], f"Handoff confirmed\n{marker}")
        guidance.call.assert_called_with("pane", "list", process_timeout=2)
        self.assertFalse(old_records.pop("closed").exists())
        self.assertTrue(all(path.exists() for path in old_records.values()))

    def test_incomplete_inventory_or_unlink_failure_does_not_fail_confirmed_turn(self):
        guidance = seat.Seat.__new__(seat.Seat)
        guidance.caller = "w1:p1"
        guidance.workspace = "w1"
        guidance.caller_identity = TARGET | {
            "pane_id": guidance.caller,
            "terminal_id": "caller",
        }
        receipt = self.root / "receipt"
        old = TARGET | {"pane_id": "w1:p4", "terminal_id": "old"}
        with seat.prompt_attempt(self.root, SOCKET, old, receipt, False):
            pass
        with seat.attempt_lock(self.root, SOCKET, old) as (old_path, _):
            pass
        unlink = Path.unlink

        def fail_only_for_old(path, *args, **kwargs):
            if path == old_path:
                raise PermissionError("fixture")
            return unlink(path, *args, **kwargs)

        for index, problem in enumerate(
            ("missing caller", "missing terminal", "partial", "timeout", "unlink"), 5
        ):
            with self.subTest(problem=problem):
                current = TARGET | {
                    "pane_id": f"w1:p{index}",
                    "terminal_id": problem.replace(" ", "-"),
                }
                panes = [guidance.caller_identity, current]
                payload = {"type": "pane_list", "panes": panes}
                if problem == "missing caller":
                    panes.pop(0)
                if problem == "missing terminal":
                    panes.append({"pane_id": "w1:p9"})
                if problem == "partial":
                    payload["truncated"] = True
                guidance.call = Mock(
                    return_value={"id": "cli:pane:list", "result": payload}
                )
                if problem == "timeout":
                    guidance.call.side_effect = LbError("transport timeout", 4)
                with patch.object(Path, "unlink", fail_only_for_old):
                    with seat.prompt_attempt(
                        self.root,
                        SOCKET,
                        current,
                        receipt,
                        False,
                        inventory=lambda: guidance.retirement_inventory(current),
                    ):
                        pass
                self.assertTrue(old_path.exists())
                with self.assertRaisesRegex(LbError, "already submitted"):
                    with seat.prompt_attempt(
                        self.root, SOCKET, current, receipt, False
                    ):
                        self.fail("the new claim was not confirmed")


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
        (self.scratch / ".lbkit").mkdir(mode=0o700)
        self.enterContext(
            patch.object(seat, "machine_id", return_value="example-machine")
        )

    def test_processes_compete_across_directories_and_receipt_copies(self):
        main, linked = self.scratch / "main", self.scratch / "linked"
        git_env = {
            **{
                key: value
                for key, value in os.environ.items()
                if not key.startswith("GIT_")
            },
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        for command in (
            ["init", "--quiet", str(main)],
            [
                "-C",
                str(main),
                "-c",
                "user.name=Example",
                "-c",
                "user.email=test@example.com",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "--quiet",
                "--allow-empty",
                "-m",
                "Fixture",
            ],
            ["-C", str(main), "worktree", "add", "--quiet", "--detach", str(linked)],
        ):
            subprocess.run(
                ["git", *command], env=git_env, check=True, capture_output=True
            )
        self.assertEqual(seat.attempt_anchor(main), main.resolve() / ".git")
        self.assertEqual(seat.attempt_anchor(linked), seat.attempt_anchor(main))
        ctx = multiprocessing.get_context("spawn")
        barrier, result, release = ctx.Barrier(2), ctx.Queue(), ctx.Event()
        self.addCleanup(result.close)
        children = []
        for root, name in ((main, "first"), (linked, "second")):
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
                    root,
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
                any("Another guidance operation is active" in item for item in outcomes)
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
            with seat.prompt_attempt(
                linked, SOCKET, TARGET, self.scratch / "new-copy", False
            ):
                self.fail("crashed attempt was forgotten")

    def test_timeout_is_scoped_to_socket_and_creation_target(self):
        receipt = self.scratch / "original"
        with self.assertRaises(RuntimeError):
            with seat.prompt_attempt(self.scratch, SOCKET, TARGET, receipt, True):
                raise RuntimeError("timed out")
        copy = self.scratch / "copy"
        with self.assertRaisesRegex(LbError, "Unresolved.*Read back"):
            with seat.prompt_attempt(self.scratch, SOCKET, TARGET, copy, False):
                self.fail("unresolved neutral allowed context")
        for socket, target in (
            (SOCKET, TARGET | {"terminal_id": "other-terminal"}),
            ("/example/other.sock", TARGET),
        ):
            with seat.prompt_attempt(self.scratch, socket, target, copy, False):
                pass

    def test_incomplete_legacy_record_persists_across_copies_after_discovery(self):
        original = self.scratch / "original"
        journal = original.with_suffix(".attempts")
        journal.write_text("attempted neutral token -\n")
        journal.chmod(0o600)
        for receipt in (original, self.scratch / "copy"):
            with self.assertRaisesRegex(LbError, "Unresolved.*Read back"):
                with seat.prompt_attempt(self.scratch, SOCKET, TARGET, receipt, False):
                    self.fail("legacy hold ignored")

    def test_confirmed_legacy_neutral_permits_context(self):
        original = self.scratch / "original"
        journal = original.with_suffix(".attempts")
        journal.write_text("attempted neutral token -\nconfirmed neutral token -\n")
        journal.chmod(0o600)
        with seat.prompt_attempt(
            self.scratch, SOCKET, TARGET, original, False, lambda neutral: neutral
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
            with self.subTest(path=path), TemporaryDirectory() as scratch:
                (Path(scratch) / ".lbkit").mkdir(mode=0o700)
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
                        root=Path(scratch),
                        receipt_path=Path(scratch) / "receipt.json",
                    )

    def test_confirmed_neutral_allows_context_once_across_receipts(self):
        original, copy = self.scratch / "original", self.scratch / "copy"
        with seat.prompt_attempt(self.scratch, SOCKET, TARGET, original, True):
            pass
        with self.assertRaisesRegex(LbError, "already submitted"):
            with seat.prompt_attempt(self.scratch, SOCKET, TARGET, copy, True):
                self.fail("confirmed neutral replay admitted")
        with seat.prompt_attempt(self.scratch, SOCKET, TARGET, copy, False):
            pass
        with self.assertRaisesRegex(LbError, "already submitted"):
            with seat.prompt_attempt(self.scratch, SOCKET, TARGET, original, False):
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
                TARGET,
                CWD,
                "codex",
                "token",
                None,
                None,
                1,
                root=self.scratch,
                receipt_path=receipt,
            )
        with self.assertRaisesRegex(LbError, "Unresolved.*Read back"):
            with seat.prompt_attempt(
                self.scratch, SOCKET, TARGET, self.scratch / "copy.json", True
            ):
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
                root=self.scratch,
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
                root=self.scratch,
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
                root=self.scratch,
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
                    root=self.scratch,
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
