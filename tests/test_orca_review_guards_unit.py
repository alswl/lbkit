import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from logbook_cli import configuration, unified
from logbook_cli.adapters import orca
from logbook_cli.document import LbError
from logbook_cli.services import orca_claim, orca_delivery, readiness, task_coordination


class OrcaReviewGuardsTest(unittest.TestCase):
    def test_started_without_result_is_unsettled_even_with_start_fact(self):
        operation = {
            "outcome": "submitted", "notification": {},
            "request": {"task_id": "T", "binding_id": "B"},
            "claim": {"started": {"position": 2}, "result": None},
        }
        execution = {
            "operations": {"O": operation},
            "facts": [{"kind": "business-action", "operation_id": "O", "outcome": "started"}],
        }
        self.assertFalse(readiness.unresolved_operation(execution, "T"))
        self.assertTrue(readiness.unsettled_orca_operation(execution, "T"))
        with (
            patch("logbook_cli.services.task_coordination.read_document") as document,
            patch("logbook_cli.services.task_coordination.require_synced") as synced,
            patch("logbook_cli.services.agent_observation._input", return_value={"basis": "test"}),
            patch("logbook_cli.services.run_ownership.require_coordinator"),
            patch.object(unified, "writer", return_value=nullcontext()),
            patch.object(unified, "publish_run") as publish,
        ):
            doc = SimpleNamespace(root=Path("/example"), path=Path("/example/log.md"))
            document.return_value = doc
            synced.return_value = doc, SimpleNamespace(human=False)
            runtime = task_coordination.initial_runtime() | {
                "assignee": {"kind": "agent", "subject_id": "worker"},
                "current_binding_id": "B",
            }
            run = {"identity": {}, "execution": execution | {"tasks": {"T": runtime}}}
            with patch.object(unified, "locate", return_value=(None, run)):
                with self.assertRaisesRegex(LbError, "Reconcile"):
                    task_coordination.mutate(
                        doc.root, "log.md", "T", "input.json",
                        unified.section_token(run, "execution"), False, "unassign",
                    )
            publish.assert_not_called()
        operation["claim"]["result"] = {"position": 4}
        self.assertFalse(readiness.unsettled_orca_operation(execution, "T"))

    def test_operation_result_rejects_another_turn_on_the_same_binding(self):
        binding = {"assignment_revision": 3, "adapter": "herdr"}
        runtime = {"current_binding_id": "B", "assignment_revision": 3,
                   "execution_bindings": {"B": binding}}
        execution = {
            "operations": {"O": {"outcome": "submitted", "request": {
                "task_id": "T", "binding_id": "B", "binding_digest": unified.digest(binding),
            }}},
            "facts": [{"kind": "business-action", "operation_id": "O", "outcome": "started"}],
        }
        source = {"binding_id": "B", "operation_id": "O", "assignment_revision": 3, "event_id": "event"}
        native = {"pane_id": "pane", "session_id": "session"}
        event = {"id": "event", "observation": {
            "kind": "settled", "operation_id": "old", "binding": native,
            "native_completion": {"terminal_id": "terminal", "state_change_seq": 5},
        }}
        with patch.object(task_coordination, "native_binding", return_value=native):
            with self.assertRaisesRegex(LbError, "does not match"):
                task_coordination.validate_operation_result(execution, runtime, "T", source, [event])
            event["observation"]["operation_id"] = "O"
            task_coordination.validate_operation_result(execution, runtime, "T", source, [event])
        del event["observation"]["operation_id"]
        baseline = {"terminal_id": "terminal", "state_change_seq": 3}
        with (
            patch.object(task_coordination, "native_binding", return_value=native),
            patch("logbook_cli.adapters.herdr.prompt_baseline", return_value=baseline),
        ):
            task_coordination.validate_operation_result(execution, runtime, "T", source, [event])
            baseline["terminal_id"] = "older-terminal"
            with self.assertRaisesRegex(LbError, "does not match"):
                task_coordination.validate_operation_result(execution, runtime, "T", source, [event])
        task_coordination.result_value(runtime, ["result"], {
            "ref": "result", "source": {"binding_id": "B"}, "observed_at": "2000-01-01T00:00:00Z",
        })
        self.assertEqual(runtime["result_sources"]["result"]["source"], {"binding_id": "B"})

    def test_original_resume_receipt_can_be_read_without_submitted_marker(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.assertEqual(orca_delivery.read_resume_receipt(directory, "notice"), {"state": "unknown"})
            (directory / "origin").write_text(json.dumps({"sender_handle": "term_one", "runtime_id": "rt"}))
            (directory / "sender").write_text("term_one")
            (directory / "receipt").write_text(json.dumps({
                "ok": True, "_meta": {"runtimeId": "rt"}, "result": {"message": {"id": "message"}},
            }))
            status = orca_delivery.read_resume_receipt(directory, "notice")
            self.assertEqual(status["state"], "submitted")
            self.assertEqual(status["receipt"]["message_id"], "message")
            self.assertFalse((directory / "submitted").exists())

    def test_sender_refuses_replaced_instance_before_recipient_lookup(self):
        binding = {
            "adapter": "orca", "machine": "local", "session_id": "orca_session_id:seat",
            "runtime_locator": {"runtime_id": "rt", "worktree_id": "work",
                                "worktree_instance_id": "original"},
            "work_context": {"working_directory": "/work"},
        }
        terminal = {
            "handle": "term_one", "worktreeId": "work", "worktreePath": "/work",
            "tabId": "tab", "leafId": "leaf", "incarnationId": "inc", "ptyId": "pty",
            "connected": True,
        }
        with tempfile.TemporaryDirectory() as temporary:
            origin = Path(temporary) / "origin"
            origin.write_text(json.dumps({"sender_handle": "term_one", "runtime_id": "rt"}))
            with (
                patch.dict(orca.os.environ, {"ORCA_TERMINAL_HANDLE": "term_one"}),
                patch.object(orca, "request", side_effect=[
                    ("rt", {"terminal": terminal}),
                    ("rt", {"worktree": {"id": "work", "instanceId": "replacement", "path": "/work"}}),
                ]),
                patch.object(orca, "inspect") as inspect,
            ):
                with self.assertRaisesRegex(LbError, "instance changed"):
                    orca.sender_preflight("/orca", binding, "identity:workspace", origin)
                inspect.assert_not_called()

    def test_complete_transcript_window_does_not_accept_more_than_official_limit(self):
        entry = {"kind": "message", "role": "user", "text": "entry"}
        with self.assertRaisesRegex(LbError, "cannot be authenticated"):
            orca.transcript_snapshot({
                "orcaSessionId": "session", "limited": True, "entries": [entry] * 101,
            }, "orca_session_id:session")

    def test_recovery_returns_identical_bytes_without_rewriting_started_fact(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            doc = SimpleNamespace(root=root, path=root / "log.md")
            (root / "body").write_text("original")
            from hashlib import sha256
            binding = {"adapter": "orca", "session_id": "session", "assignment_revision": 2,
                       "subject": {"kind": "agent", "subject_id": "worker"}}
            runtime = {"current_binding_id": "B", "assignment_revision": 2,
                       "assignee": binding["subject"], "execution_bindings": {"B": binding}}
            claim = orca_claim.initial("body", "challenge") | {"started": {"position": 1}, "peer": {"pid": 2}}
            operation = {"id": "O", "outcome": "submitted", "notification": {"notice": "N"},
                         "receipt": {"message_id": "M"}, "claim": claim, "request": {
                             "run_id": "R", "task_id": "T", "binding_id": "B", "session_id": "session",
                             "binding_digest": unified.digest(binding),
                             "message_digest": sha256(b"original").hexdigest(),
                         }}
            run = {"identity": {"run_id": "R"}, "execution": {
                "tasks": {"T": runtime}, "operations": {"O": operation}, "facts": [{"id": "started"}],
            }}
            with (
                patch("logbook_cli.repository.read_document", return_value=doc),
                patch("logbook_cli.repository.require_synced", return_value=(
                    doc, SimpleNamespace(human=False, effective_state="active", annotations=[]),
                )),
                patch("logbook_cli.document.require_preflight_clear"),
                patch("logbook_cli.lifecycle.get", return_value={"value": "active"}),
                patch("logbook_cli.execution.require_delegation"),
                patch("logbook_cli.services.orca_peer.require_anchor"),
                patch("logbook_cli.services.orca_ownership.reserve", return_value=nullcontext()),
                patch.object(orca, "inspect"),
                patch.object(unified, "writer", return_value=nullcontext()),
                patch.object(unified, "locate", return_value=(None, run)),
                patch.object(unified, "publish_run") as publish,
            ):
                def recover(challenge):
                    return orca_claim.recover(
                        root, "log.md", "N", "M", unified.section_token(run, "execution"), challenge,
                    )
                self.assertEqual(recover("challenge")["instruction"], "original")
                with (
                    patch("logbook_cli.task_identity.task_dependencies", return_value=["upstream"]),
                    patch("logbook_cli.task_identity.lookup", return_value=(SimpleNamespace(effective_state="active"),)),
                    self.assertRaisesRegex(LbError, "blocked dependencies"),
                ):
                    recover("challenge")
                with self.assertRaisesRegex(LbError, "challenge"):
                    recover("wrong")
                (root / "body").write_text("updated")
                with self.assertRaisesRegex(LbError, "changed"):
                    recover("challenge")
                runtime["current_binding_id"] = None
                with self.assertRaisesRegex(LbError, "no longer grants"):
                    recover("challenge")
                publish.assert_not_called()


    def test_legacy_herdr_only_configuration_and_binding_still_have_original_defaults(self):
        value = {"version": "0.2.0", "settings": {"runtime": {"herdr": {"label_prefix": "^"}}},
                 "agents": {}}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "lbkit.yaml").write_bytes(configuration.encode(value))
            self.assertEqual(configuration.resolve(root)["runtime_adapter"], "herdr")
        legacy = {"machine": "local", "session_id": "session", "observed_at": "2000-01-01T00:00:00Z",
                  "basis": "observed", "runtime_locator": {"workspace_id": "w1", "tab_id": "w1:t1",
                  "pane_id": "w1:p1", "agent_id": "codex", "server": "default"}}
        self.assertEqual(task_coordination.native_binding(legacy)["session_id"], "session")

    def test_orca_same_display_name_is_never_a_lookup_key(self):
        rows = [{"id": "A", "displayName": "same"}, {"id": "B", "displayName": "same"}]
        with self.assertRaisesRegex(LbError, "missing or ambiguous"):
            orca.unique(rows, lambda row: row["id"] == "same", "worktree")
        self.assertEqual(orca.unique(rows, lambda row: row["id"] == "A", "worktree"), rows[0])


    def test_notification_uses_the_verified_official_identity_selector(self):
        binding = {
            "runtime_locator": {"runtime_id": "rt", "worktree_id": "work",
                                "worktree_instance_id": "instance"},
            "work_context": {"working_directory": "/work"},
        }
        native = {"id": "work", "instanceId": "instance", "path": "/work",
                  "identity": {"key": "fresh"}}
        with (
            patch.object(orca, "worktree_selector", return_value="id:work"),
            patch.object(orca, "request", return_value=("rt", {"worktree": native})) as request,
        ):
            self.assertEqual(orca.notification_selector("/orca", binding), "identity:fresh")
            self.assertEqual(request.call_args.args[-1], "identity:fresh")
            native.pop("identity")
            with self.assertRaisesRegex(LbError, "no official identity selector"):
                orca.notification_selector("/orca", binding)


    def test_early_notice_waits_for_receiver_safe_publication_without_a_write(self):
        root = Path("/example")
        doc = SimpleNamespace(root=root, path=root / "log.md")
        original = {"id": "op", "outcome": "unknown", "claim": {},
                    "request": {"session_id": "session"},
                    "notification": {"notice": "notice"}}
        submitted = original | {"outcome": "submitted", "receipt": {"message_id": "message"}}
        pending = {"identity": {}, "execution": {"operations": {"op": original}}}
        committed = {"identity": {}, "execution": {"operations": {"op": submitted}}}
        with (
            patch("logbook_cli.repository.read_document", return_value=doc),
            patch.object(unified, "locate", side_effect=[(None, pending), (None, committed)]),
            patch.object(unified, "writer") as writer,
            patch.object(orca_claim, "current_binding"),
            patch.object(orca_claim.time, "sleep") as pause,
            patch.object(orca_delivery, "persisted_receipt", side_effect=LbError("sender stopped", 4)),
        ):
            # The coordinator may publish a recovered original receipt between samples.
            result = orca_claim.context(root, "log.md", "notice", "message")
            self.assertEqual(result["business_status"], "awaiting_claim")
            pause.assert_called_once()
            writer.assert_not_called()

    def test_early_notice_rejects_message_id_from_another_delivery(self):
        root = Path("/example")
        doc = SimpleNamespace(root=root, path=root / "log.md")
        operation = {"outcome": "unknown", "claim": {}, "request": {"session_id": "session"},
                     "notification": {"notice": "notice"}}
        run = {"identity": {}, "execution": {"operations": {"op": operation}}}
        with (
            patch("logbook_cli.repository.read_document", return_value=doc),
            patch.object(unified, "locate", return_value=(None, run)),
            patch.object(orca_claim, "current_binding"),
            patch.object(orca_delivery, "persisted_receipt", return_value={"message_id": "original"}),
        ):
            with self.assertRaisesRegex(LbError, "message ID differs"):
                orca_claim.context(root, "log.md", "notice", "other")
