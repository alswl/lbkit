"""Unit coverage for Captain admission and recovery failure boundaries."""

import hashlib
import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import click

from logbook_cli.commands.guidance import register_admission
from logbook_cli.document import LbError
from logbook_cli.services import captain_handoff as service

CAPTAIN = {
    "server": "fixture",
    "socket": "/example/herdr.sock",
    "session_id": "rowan",
    "runtime": "codex",
}
TARGET = {"workspace_id": "w1", "tab_id": "w1:t2", "pane_id": "w1:p2"}
REPORT = {
    "guidance": "Use the reviewed inputs",
    "actions_taken": "Checked the inputs",
    "decisions": "Keep the original scope",
    "remaining_work": "Run the authorized checks",
    "sources": "Verified conversation reference",
}


class CaptainHandoffTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.authority = {
            "run_id": "fixture-run",
            "binding_id": "mira",
            "assignment_revision": 1,
        }
        self.authorization = {
            "generation": 1,
            "authority": self.authority,
            "basis": None,
        }
        self.entry = {
            "captain": CAPTAIN,
            "phase": "held",
            "id": "a",
            "root": str(self.base),
            "log": "fiction.md",
            "task_id": "one",
            "binding_id": "mira",
            "sailor": TARGET,
            "start_authority": self.authority,
        }
        self.key = self.entry["id"]
        service.save(self.base, {self.key: self.entry})

    def test_independent_roots_share_the_operator_scope(self):
        first, second = (self.base / name for name in ("first", "second"))
        for directory in (first, second):
            directory.mkdir()
            (directory / ".git").mkdir()
        with patch.object(
            service.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(self.base))
        ):
            self.assertEqual(service.authority(), self.base / ".lbkit-guidance")
            shared = service.authority(create=True)
            service.save(shared, {self.key: self.entry})
            for directory in (first, second):
                with patch.dict(service.os.environ, {"HOME": str(directory)}):
                    with patch.object(service, "caller", return_value=CAPTAIN):
                        with (
                            self.assertRaisesRegex(LbError, "advancement held"),
                            service.admission(),
                        ):
                            self.fail("root bypassed the host-wide hold")
            with patch.object(
                service, "caller", return_value=CAPTAIN | {"session_id": "another"}
            ):
                with service.admission():
                    pass

    def test_unused_profile_stays_clean_and_first_activation_fences_inflight(self):
        with patch.object(
            service.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(self.base))
        ):
            with service.admission():
                self.assertFalse(service.authority().exists())
                with self.assertRaisesRegex(LbError, "admission busy"):
                    service.authority(create=True)
            self.assertFalse(service.authority().exists())
            self.assertTrue(service.authority(create=True).is_dir())

    def test_unknown_caller_does_not_bypass_gate(self):
        with (
            patch.object(service, "authority", return_value=self.base),
            patch.object(service, "caller", side_effect=LbError("unknown", 4)),
        ):
            with (
                self.assertRaisesRegex(LbError, "identity unavailable"),
                service.admission(),
            ):
                self.fail("unknown caller bypassed the host-wide hold")

    def test_start_waits_for_prior_captain_admission_without_blocking_another(self):
        service.save(self.base, {})
        with (
            patch.object(service, "authority", return_value=self.base),
            patch.object(service, "caller", return_value=CAPTAIN) as caller,
            service.admission(),
        ):
            with self.assertRaisesRegex(LbError, "admission busy"), service.starting():
                self.fail("handoff started during a previously admitted effect")
            caller.return_value = CAPTAIN | {"session_id": "another"}
            with service.admission():
                pass

    def test_skill_verification_runs_during_admission_and_guidance_hold(self):
        cli = click.Group()
        skills = click.Group("skill")
        cli.add_command(skills)
        verify = click.Command("verify-execution", callback=lambda: "verified")
        write = click.Command("record-usage", callback=lambda: self.fail("write ran"))
        skills.add_command(verify)
        skills.add_command(write)
        register_admission(cli)

        with (
            patch.object(service, "authority", return_value=self.base),
            patch.object(service, "caller", return_value=CAPTAIN),
        ):
            service.save(self.base, {})
            with service.admission():
                self.assertEqual(verify.callback(), "verified")
                with self.assertRaisesRegex(LbError, "admission busy"):
                    write.callback()

            service.save(self.base, {self.key: self.entry})
            self.assertEqual(verify.callback(), "verified")
            with self.assertRaisesRegex(LbError, "advancement held"):
                write.callback()

    def test_start_waits_for_prior_unattributed_admission(self):
        service.save(self.base, {})
        with (
            patch.object(service, "authority", return_value=self.base),
            patch.object(service, "caller", side_effect=LbError("unknown", 4)),
            service.admission(),
        ):
            with patch.object(service, "caller", return_value=CAPTAIN):
                with (
                    self.assertRaisesRegex(LbError, "admission busy"),
                    service.starting(),
                ):
                    self.fail("handoff started during unattributed work")

    def test_pane_environment_cannot_impersonate_another_pane(self):
        info = {"result": {"process_info": {"pane_id": "w1:p2", "shell_pid": 700}}}
        with (
            patch.object(service.herdr, "invoke", return_value=info),
            patch.object(service.os, "getpid", return_value=702),
            patch.object(
                service.subprocess,
                "run",
                return_value=SimpleNamespace(stdout="702 701\n701 1"),
            ),
        ):
            with self.assertRaisesRegex(LbError, "does not belong"):
                service.require_caller_process("fixture", "w1:p2")

    def test_superseded_return_cannot_release_new_gate(self):
        with self.assertRaisesRegex(LbError, "unknown or superseded"):
            service.current(self.base, "stale")

    def test_return_signature_binds_current_context_and_leaves_gate_held(self):
        signer = b"test signer fixture"
        (self.base / service.SIGNERS).write_bytes(signer)
        (self.base / "return.sig").write_bytes(b"fixture signature")
        self.entry["signer_digest"] = hashlib.sha256(signer).hexdigest()
        service.save(self.base, {self.key: self.entry})
        scope = {key: CAPTAIN[key] for key in ("server", "socket")}
        with (
            patch.object(service.unified, "writer", return_value=nullcontext()),
            patch.object(service, "read_document", return_value=None),
            patch.object(service, "task_authority", return_value=self.authority),
            patch.object(service, "server_identity", return_value=scope),
            patch.object(
                service.subprocess, "run", return_value=SimpleNamespace(returncode=1)
            ) as verify,
        ):
            with self.assertRaisesRegex(LbError, "could not be verified"):
                service.admit_return(self.base, self.base, "a", "return.sig")
            self.assertEqual(service.load(self.base)[self.key]["phase"], "held")
            challenge = json.loads(verify.call_args.kwargs["input"])
            self.assertEqual(challenge["captain"], CAPTAIN)
            self.assertEqual(challenge["id"], self.key)
            self.assertEqual(challenge["binding_id"], "mira")
            verify.return_value.returncode = 0
            self.assertEqual(
                service.admit_return(self.base, self.base, "a", "return.sig")["phase"],
                "recovering",
            )
            with self.assertRaisesRegex(LbError, "freshly signed recovery basis"):
                service.admit_return(self.base, self.base, "a", "return.sig")

    def test_no_report_before_explicit_return(self):
        with patch.object(service, "caller", return_value=CAPTAIN):
            with self.assertRaisesRegex(LbError, "verified Admiral return"):
                service.finish_recovery(self.base, "a", REPORT)

    def test_focus_verifies_all_three_selected_handles(self):
        with (
            patch.object(service, "verify_target"),
            patch.object(
                service,
                "snapshot",
                return_value={
                    "focused_workspace_id": "w1",
                    "focused_tab_id": "w1:t2",
                    "focused_pane_id": "w1:p3",
                },
            ),
        ):
            self.assertFalse(service.selected(CAPTAIN, TARGET))

    def test_sync_failure_preserves_hold_and_retry_reuses_report(self):
        self.entry["phase"] = "recovering"
        self.entry["recovery_authorization"] = self.authorization
        service.save(self.base, {self.key: self.entry})
        line = "Guidance handoff a generation 1 " + json.dumps(
            REPORT
            | {"recovery_authority_digest": service.identity_key(self.authorization)},
            sort_keys=True,
        )
        task = SimpleNamespace(stage="Build", text="Review outputs", annotations=[])
        doc = SimpleNamespace(
            token="sample", root=self.base, path=self.base / "fiction.md"
        )
        with (
            patch.object(service, "caller", return_value=CAPTAIN),
            patch.object(service, "read_document", return_value=doc),
            patch.object(service, "lookup", return_value=(task, None, None)),
            patch.object(service, "task_authority", return_value=self.authority),
            patch.object(service.unified, "writer", return_value=nullcontext()),
            patch.object(service.tasks, "note") as note,
            patch.object(
                service, "sync_document", side_effect=LbError("sync failed", 4)
            ) as sync,
            patch.object(service, "require_synced", return_value=(doc, task)),
        ):
            with self.assertRaisesRegex(LbError, "sync failed"):
                service.finish_recovery(self.base, "a", REPORT)
            self.assertEqual(service.load(self.base)[self.key]["phase"], "recovering")
            self.assertEqual(note.call_count, 1)
            task.annotations.append(SimpleNamespace(value=line))
            sync.side_effect = None
            self.assertEqual(
                service.finish_recovery(self.base, "a", REPORT)["phase"],
                "released",
            )
            self.assertEqual(note.call_count, 1)
            self.assertEqual(
                service.finish_recovery(self.base, "a", REPORT)["phase"],
                "released",
            )
            self.assertEqual(sync.call_count, 2)

    def test_other_run_unknown_delivery_fences_only_its_captain(self):
        doc = SimpleNamespace(
            root=self.base / "other-root", path=self.base / "other.md"
        )
        with service.delivery_scope(self.base, CAPTAIN, True):
            service.record_delivery(doc, "operation")
        (marker,) = self.base.glob(service.DELIVERY_PREFIX + "*.json")
        with (
            patch.object(service, "read_document", return_value=doc) as read,
            patch.object(
                service.execution,
                "read",
                return_value=(
                    self.base / "journal.json",
                    b"",
                    {
                        "operations": [{"id": "operation", "outcome": "unknown"}],
                    },
                ),
            ) as journal,
        ):
            service.require_settled_deliveries(
                self.base, CAPTAIN | {"session_id": "other"}
            )
            read.assert_not_called()
            with self.assertRaisesRegex(LbError, "unresolved Captain delivery"):
                service.require_settled_deliveries(self.base, CAPTAIN)
            read.assert_called_once_with(
                str(doc.root), str(doc.path), load_dependencies=False
            )
            self.assertTrue(marker.exists())
            journal.return_value[2]["operations"][0]["outcome"] = "submitted"
            service.require_settled_deliveries(self.base, CAPTAIN)
            self.assertFalse(marker.exists())

    def test_lost_terminal_requires_signed_loss_and_keeps_recovery_held(self):
        signers = b"fixture signer"
        (self.base / service.SIGNERS).write_bytes(signers)
        (self.base / "return.sig").write_bytes(b"fixture signature")
        self.entry.update(
            phase="focus_pending",
            sailor=TARGET | {"terminal_id": "lost-terminal"},
            signer_digest=hashlib.sha256(signers).hexdigest(),
        )
        service.save(self.base, {self.key: self.entry})
        basis = "Operator observed the original terminal close"
        with (
            patch.object(service.unified, "writer", return_value=nullcontext()),
            patch.object(service, "read_document", return_value=None),
            patch.object(service, "task_authority", return_value=self.authority),
            patch.object(
                service,
                "server_identity",
                return_value={key: CAPTAIN[key] for key in ("server", "socket")},
            ),
            patch.object(
                service,
                "snapshot",
                return_value={
                    "panes": [{"terminal_id": "lost-terminal"}],
                },
            ) as snapshot,
            patch.object(
                service.subprocess, "run", return_value=SimpleNamespace(returncode=1)
            ) as verify,
        ):
            with self.assertRaisesRegex(LbError, "still present"):
                service.admit_return(self.base, self.base, "a", "return.sig", basis)
            verify.assert_not_called()
            snapshot.return_value = {"panes": [{"terminal_id": "other-terminal"}]}
            with self.assertRaisesRegex(LbError, "could not be verified"):
                service.admit_return(self.base, self.base, "a", "return.sig", basis)
            self.assertEqual(service.load(self.base)["a"]["phase"], "focus_pending")
            self.assertEqual(
                json.loads(verify.call_args.kwargs["input"])["focus_loss_basis"], basis
            )
            verify.return_value.returncode = 0
            result = service.admit_return(
                self.base, self.base, "a", "return.sig", basis
            )
            self.assertEqual(result["phase"], "recovering")
            self.assertEqual(result["focus_loss_basis"], basis)
            self.assertNotIn("focus_confirmation", result)
        with (
            patch.object(service, "authority", return_value=self.base),
            patch.object(service, "caller", return_value=CAPTAIN),
            self.assertRaisesRegex(LbError, "advancement held"),
            service.admission(),
        ):
            self.fail("signed focus loss released the Captain before recovery")

    def test_binding_rechecked_under_writer_before_effect(self):
        service.save(self.base, {})
        (self.base / service.SIGNERS).write_text("fixture")
        doc = SimpleNamespace(
            root=self.base, path=self.base / "test.md", data=b"fixture"
        )
        old = {"id": "mira"}
        runtime = {"current_binding_id": "mira", "execution_bindings": {"mira": old}}
        changed = {"current_binding_id": "other", "execution_bindings": {"mira": old}}
        native = TARGET | {
            "machine": "local",
            "server": "fixture",
            "session_id": "sailor",
        }
        context = dict(
            task="fixture", progress="none", questions="format", constraints="fictional"
        )
        nonce = "a" * 32
        receipt = f"GUIDANCE-READY {service.identity_key(context)} {nonce}"
        current = context | {"sailor_receipt": nonce}
        with (
            patch.object(service, "require_synced", return_value=(doc, None)),
            patch.object(
                service.execution, "read", return_value=(None, b"", {"operations": []})
            ),
            patch.object(service.execution, "require_token"),
            patch.object(
                service.task_coordination,
                "show",
                side_effect=[{"runtime": runtime}, {"runtime": changed}],
            ),
            patch.object(
                service.task_coordination, "native_binding", return_value=native
            ),
            patch.object(service, "verify_target", return_value="terminal"),
            patch.object(service.herdr, "invoke", return_value=receipt),
            patch.object(
                service.unified, "writer", return_value=nullcontext()
            ) as writer,
            patch.object(service, "focus") as focus,
        ):
            with self.assertRaisesRegex(LbError, "binding changed before focus"):
                service.start(
                    self.base,
                    self.base,
                    CAPTAIN,
                    "test.md",
                    "one",
                    "mira",
                    "token",
                    current,
                )
            writer.assert_called_once_with(doc.root, doc.path)
            focus.assert_not_called()
            self.assertEqual(service.load(self.base), {})

    def test_visible_release_is_fenced_until_directory_sync_succeeds(self):
        released = self.entry | {"phase": "released", "recovery_report": REPORT}
        with patch.object(
            service.os, "fsync", side_effect=[None, OSError("disk unavailable")]
        ):
            with self.assertRaisesRegex(LbError, "durability unknown"):
                service.save(self.base, {"a": released})
        self.assertEqual(service.load(self.base)["a"]["phase"], "released")
        with (
            patch.object(service, "authority", return_value=self.base),
            patch.object(service, "caller", return_value=CAPTAIN),
        ):
            with patch.object(
                service.os, "fsync", side_effect=OSError("disk unavailable")
            ):
                with self.assertRaisesRegex(LbError, "durability unknown"):
                    service.finish_recovery(self.base, "a", REPORT)
                with (
                    self.assertRaisesRegex(LbError, "durability unknown"),
                    service.admission(),
                ):
                    self.fail(
                        "visible release admitted advancement without durable publication"
                    )
            self.assertEqual(
                service.finish_recovery(self.base, "a", REPORT)["phase"], "released"
            )
            with service.admission():
                pass

    def test_authority_fingerprint_tracks_assignment_and_delegation_not_progress(self):
        doc = SimpleNamespace(root=self.base, path=self.base / "fiction.md")
        task = SimpleNamespace(text="Fixture task", annotations=[], human=False)
        runtime = service.task_coordination.initial_runtime()
        execution = {"tasks": {"one": runtime}, "facts": []}
        run = {"identity": {"run_id": "fixture-run"}, "execution": execution}
        with (
            patch.object(service, "lookup", return_value=(task, None, None)),
            patch.object(service.unified, "locate", return_value=(None, run)),
        ):
            original = service.task_authority(doc, "one")
            execution["facts"].append({"kind": "business-action", "id": "progress"})
            self.assertEqual(service.task_authority(doc, "one"), original)
            execution["facts"].append({"kind": "delegation-release", "id": "authority"})
            delegated = service.task_authority(doc, "one")
            self.assertNotEqual(delegated, original)
            runtime["assignment_revision"] += 1
            self.assertNotEqual(service.task_authority(doc, "one"), delegated)

    def test_legacy_recovery_needs_new_proof_and_a_new_generation(self):
        self.entry.update(phase="recovering", return_signature_digest="old-proof")
        self.entry.pop("start_authority")
        with (
            patch.object(
                service,
                "read_document",
                return_value=SimpleNamespace(
                    root=self.base, path=self.base / "fixture.md"
                ),
            ),
            patch.object(service, "task_authority", return_value=self.authority),
            patch.object(
                service.unified,
                "locate",
                return_value=(
                    None,
                    {
                        "execution": {
                            "tasks": {
                                "one": {"execution_bindings": {"mira": {"id": "mira"}}}
                            }
                        },
                    },
                ),
            ) as run,
            patch.object(
                service.task_coordination, "native_binding", return_value=TARGET
            ),
        ):
            with self.assertRaisesRegex(LbError, "freshly signed recovery basis"):
                service.recovery_proposal(self.entry, None)
            proposal = service.recovery_proposal(self.entry, "Review the current Task")
            run.return_value[1]["execution"]["tasks"] = {}
            with self.assertRaisesRegex(LbError, "original handoff binding"):
                service.recovery_proposal(self.entry, "Review the current Task")
            self.assertEqual(proposal["generation"], 2)
            self.assertEqual(proposal["prior_signature_digest"], "old-proof")

    def test_changed_authority_refuses_before_note_and_after_sync_race(self):
        self.entry.update(phase="recovering", recovery_authorization=self.authorization)
        service.save(self.base, {self.key: self.entry})
        rebound = self.authority | {"binding_id": "replacement"}
        doc = SimpleNamespace(
            token="token", root=self.base, path=self.base / "fiction.md"
        )
        task = SimpleNamespace(stage="Build", text="Check fixture", annotations=[])
        with (
            patch.object(service, "caller", return_value=CAPTAIN),
            patch.object(service, "read_document", return_value=doc),
            patch.object(service, "lookup", return_value=(task, None, None)),
            patch.object(service, "task_authority", return_value=rebound) as authority,
            patch.object(service.tasks, "note") as note,
            patch.object(service, "sync_document"),
            patch.object(service, "require_synced", return_value=(doc, task)),
            patch.object(
                service.unified, "writer", return_value=nullcontext()
            ) as writer,
        ):
            with self.assertRaisesRegex(LbError, "Task authority changed"):
                service.finish_recovery(self.base, "a", REPORT)
            note.assert_not_called()
            # Assignment revocation after writing/syncing the report still
            # refuses release, even though the stale note may remain for audit.
            authority.side_effect = [
                self.authority,
                self.authority | {"assignment_revision": 2},
            ]
            with self.assertRaisesRegex(LbError, "Task authority changed"):
                service.finish_recovery(self.base, "a", REPORT)
            note.assert_called_once()
            writer.assert_called_once_with(doc.root, doc.path)
            self.assertEqual(service.load(self.base)["a"]["phase"], "recovering")

    def test_reauthorization_pins_latest_context_and_rejects_old_generation(self):
        signer = b"test signer fixture"
        (self.base / service.SIGNERS).write_bytes(signer)
        (self.base / "return.sig").write_bytes(b"fixture signature")
        self.entry.update(
            phase="recovering",
            recovery_authorization=self.authorization,
            return_signature_digest="prior-proof",
            signer_digest=hashlib.sha256(signer).hexdigest(),
        )
        service.save(self.base, {self.key: self.entry})
        # Revocation can leave the Task unassigned. A signed recovery can
        # still close out the conversation without restoring task authority.
        changed = self.authority | {"assignment_revision": 2, "binding_id": None}
        doc = SimpleNamespace(
            token="token", root=self.base, path=self.base / "fiction.md"
        )
        task = SimpleNamespace(stage="Build", text="Check fixture", annotations=[])
        basis = "Operator authorizes recovery after assignment revocation"
        with (
            patch.object(
                service,
                "server_identity",
                return_value={key: CAPTAIN[key] for key in ("server", "socket")},
            ),
            patch.object(service, "caller", return_value=CAPTAIN),
            patch.object(service, "read_document", return_value=doc),
            patch.object(service, "lookup", return_value=(task, None, None)),
            patch.object(service, "require_synced", return_value=(doc, task)),
            patch.object(service, "task_authority", return_value=changed),
            patch.object(service.unified, "writer", return_value=nullcontext()),
            patch.object(service.tasks, "note") as note,
            patch.object(service, "sync_document"),
            patch.object(
                service.subprocess, "run", return_value=SimpleNamespace(returncode=0)
            ) as verify,
        ):
            admitted = service.admit_return(
                self.base, self.base, "a", "return.sig", recovery_basis=basis
            )
            auth = admitted["recovery_authorization"]
            self.assertEqual(auth["generation"], 2)
            self.assertEqual(auth["authority"], changed)
            self.assertEqual(
                json.loads(verify.call_args.kwargs["input"])["recovery_authorization"],
                auth,
            )
            self.assertEqual(admitted["phase"], "recovering")
            with self.assertRaisesRegex(LbError, "generation changed"):
                service.finish_recovery(self.base, "a", REPORT)
            note.assert_not_called()
            note.side_effect = lambda *args: task.annotations.append(
                SimpleNamespace(value=args[4])
            )
            self.assertEqual(
                service.finish_recovery(self.base, "a", REPORT, 2)["phase"], "released"
            )
            note.assert_called_once()
            self.assertIn("generation 2", task.annotations[0].value)
            self.assertIn(basis, task.annotations[0].value)

    def test_corrupted_persisted_state_refuses_admission(self):
        (self.base / service.STATE).write_text('{"bad": {"phase": "held"}}')
        with self.assertRaisesRegex(LbError, "state is invalid"):
            service.load(self.base)
