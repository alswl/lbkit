"""Unit coverage for Captain admission and recovery failure boundaries."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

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
        self.base = Path(directory.name)
        self.entry = {
            "captain": CAPTAIN,
            "phase": "held",
            "id": "a",
            "root": str(self.base),
            "log": "fiction.md",
            "task_id": "one",
            "binding_id": "mira",
            "sailor": TARGET,
        }
        self.key = self.entry["id"]
        service.save(self.base, {self.key: self.entry})

    def test_independent_roots_share_the_operator_scope(self):
        first, second = (self.base / name for name in ("first", "second"))
        for directory in (first, second):
            directory.mkdir()
            (directory / ".git").mkdir()
        with patch.object(service.Path, "home", return_value=self.base):
            self.assertEqual(service.authority(), self.base / ".lbkit-guidance")
            shared = service.authority(create=True)
            service.save(shared, {self.key: self.entry})
            for directory in (first, second):
                with patch.object(service.Path, "cwd", return_value=directory):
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
        with patch.object(service.Path, "home", return_value=self.base):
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
            with self.assertRaisesRegex(LbError, "does not accept"):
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
        service.save(self.base, {self.key: self.entry})
        line = "Guidance handoff a " + json.dumps(REPORT, sort_keys=True)
        task = SimpleNamespace(stage="Build", text="Review outputs", annotations=[])
        doc = SimpleNamespace(token="sample")
        with (
            patch.object(service, "caller", return_value=CAPTAIN),
            patch("logbook_cli.repository.read_document", return_value=doc),
            patch("logbook_cli.task_identity.lookup", return_value=(task, None, None)),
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

    def test_corrupted_persisted_state_refuses_admission(self):
        (self.base / service.STATE).write_text('{"bad": {"phase": "held"}}')
        with self.assertRaisesRegex(LbError, "state is invalid"):
            service.load(self.base)
