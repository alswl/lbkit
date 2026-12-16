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
            "log": "fiction.md",
            "task_id": "one",
            "binding_id": "mira",
            "sailor": TARGET,
        }
        self.key = self.entry["id"]
        service.save(self.base, {self.key: self.entry})

    def test_hold_applies_by_native_identity_after_reload(self):
        with patch.object(service, "caller", return_value=CAPTAIN):
            with self.assertRaisesRegex(LbError, "advancement held"):
                service.guard(self.base)
        with patch.object(
            service, "caller", return_value=CAPTAIN | {"session_id": "another"}
        ):
            service.guard(self.base)

    def test_unknown_caller_does_not_bypass_gate(self):
        with patch.object(service, "caller", side_effect=LbError("unknown", 4)):
            with self.assertRaisesRegex(LbError, "unknown"):
                service.guard(self.base)

    def test_admission_refuses_reentry(self):
        with patch.object(service, "authority", return_value=self.base):
            with service.serialized(self.base):
                with self.assertRaisesRegex(LbError, "admission busy"):
                    with service.serialized(self.base):
                        self.fail("reentrant admission")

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
                service.finish_recovery(self.base, self.base, "a", REPORT)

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
                service.finish_recovery(self.base, self.base, "a", REPORT)
            self.assertEqual(service.load(self.base)[self.key]["phase"], "recovering")
            self.assertEqual(note.call_count, 1)
            task.annotations.append(SimpleNamespace(value=line))
            sync.side_effect = None
            self.assertEqual(
                service.finish_recovery(self.base, self.base, "a", REPORT)["phase"],
                "released",
            )
            self.assertEqual(note.call_count, 1)
            self.assertEqual(
                service.finish_recovery(self.base, self.base, "a", REPORT)["phase"],
                "released",
            )
            self.assertEqual(sync.call_count, 2)

    def test_corrupted_persisted_state_refuses_admission(self):
        (self.base / service.STATE).write_text('{"bad": {"phase": "held"}}')
        with self.assertRaisesRegex(LbError, "state is invalid"):
            service.guard(self.base)
