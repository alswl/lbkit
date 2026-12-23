import tempfile
import time
import unittest
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from threading import Event, Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

from logbook_cli.document import LbError
from logbook_cli.services import herdr_bridge


class HerdrBridgeTest(unittest.TestCase):
    def bridge(self):
        bridge = object.__new__(herdr_bridge.Bridge)
        bridge.orca_caller = {"session_id": "orca_session_id:seat"}
        bridge.executable = "/orca"
        bridge.authorized = None
        bridge.pending = {}
        bridge.pending_lock = Lock()
        bridge.resume_state = "pending"
        bridge.stopped = False
        bridge.scope = Mock()
        bridge.peer = Mock(return_value={"pid": 10})
        bridge.operate = Mock(return_value={"operation": {"id": "granted"}})
        return bridge

    def test_immutable_action_schema_denies_an_injected_target_and_unauthenticated_send(self):
        bridge = self.bridge()
        with self.assertRaisesRegex(LbError, "Unsupported"):
            bridge.request(50, {"action": "send", "binding_id": "other"})
        with self.assertRaisesRegex(LbError, "prove control"):
            bridge.request(50, {"action": "send"})
        bridge.operate.assert_not_called()

    def test_socket_peer_and_original_assistant_reply_gate_single_authorization(self):
        bridge = self.bridge()
        user = {"kind": "message", "role": "user", "text": "earlier"}
        snapshot = {"session_id": "orca_session_id:seat", "state": "done", "entries": [user]}
        with patch.object(herdr_bridge.orca, "transcript", return_value=snapshot) as read:
            prepare = bridge.request(50, {"action": "prepare"})
            command = {"action": "authorize", "challenge": prepare["challenge"]}
            with self.assertRaises(LbError):
                bridge.request(50, command)
            read.return_value = snapshot | {"entries": [
                user, {"kind": "message", "role": "assistant", "text": prepare["assistant_reply"]},
            ]}
            self.assertEqual(bridge.request(50, command), {"authorized": True})
        with self.assertRaises(LbError):
            bridge.request(50, command)
        bridge.peer.side_effect = LbError("unrelated kernel peer", 4)
        with self.assertRaisesRegex(LbError, "unrelated"):
            bridge.request(51, {"action": "send"})
        bridge.operate.assert_not_called()

    def test_send_reuses_native_guard_with_fixed_operation_and_content_digest(self):
        bridge = self.bridge()
        del bridge.operate
        bridge.root, bridge.log, bridge.task_id = "/example", "log.md", "T"
        bridge.binding_id, bridge.operation_id = "B", "O"
        bridge.binding, bridge.message, bridge.digest = {
            "session_id": "native", "runtime_locator": {"pane_id": "pane"},
        }, "/example/file", "sha"
        bridge.native = {"server": "default"}
        bridge.scope.return_value = (None, {"identity": {}, "execution": {"operations": {}}})
        with (
            patch.object(herdr_bridge.captain_handoff, "admission", return_value=nullcontext()) as admit,
            patch.object(herdr_bridge.task_coordination, "inspect", return_value={
                "observation": {"observation_token": "obs"},
            }),
            patch.object(herdr_bridge.captain_handoff, "live_agent", return_value=(
                {}, {"runtime": "codex", "session_id": "native"},
            )),
            patch.object(herdr_bridge.herdr_pickup, "probe"),
            patch.object(herdr_bridge.transport, "send_task", return_value=Mock(code=0, value={"ok": True})) as send,
        ):
            self.assertEqual(bridge.operate("send"), {"ok": True})
            self.assertEqual(send.call_args.args[:5], ("/example", "log.md", "T", "B", "O"))
            self.assertEqual(send.call_args.kwargs, {"message_sha256": "sha", "bridge_delivery": True})
            admit.assert_called_once_with(track_delivery=True)


    def test_completed_challenge_wakes_once_even_when_receipt_is_unknown(self):
        bridge = self.bridge()
        old = {"kind": "message", "role": "user", "text": "earlier"}
        reply = {"kind": "message", "role": "assistant", "text": "challenge"}
        baseline = herdr_bridge.orca_claim.prefix({"entries": [old]})
        bridge.pending[sha256(b"challenge").hexdigest()] = ({"pid": 10}, baseline)
        snapshot = {"session_id": "orca_session_id:seat", "state": "done", "entries": [old, reply]}
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch.object(herdr_bridge.orca, "transcript", return_value=snapshot),
            patch.object(herdr_bridge.orca, "inspect"),
            patch.object(herdr_bridge.orca_peer, "live_anchor", return_value=True),
            patch.object(herdr_bridge.orca, "notification", side_effect=LbError("unknown", 4)) as notify,
        ):
            directory = Path(temporary)
            stop = Event()
            deadline = time.monotonic() + 3
            self.assertTrue(herdr_bridge.resume_once(bridge, directory, stop, deadline))
            self.assertTrue(herdr_bridge.resume_once(bridge, directory, stop, deadline))
            self.assertEqual(bridge.resume_state, "unknown")
            self.assertTrue((directory / "resume").is_dir())
            notify.assert_called_once()
            self.assertEqual(notify.call_args.kwargs["resume"], "bridge")

    def test_wait_is_a_read_only_snapshot_under_a_live_run_writer(self):
        bridge = self.bridge()
        del bridge.operate
        bridge.task_id, bridge.binding_id, bridge.operation_id = "T", "B", "O"
        bridge.previous_results = set()
        run = {"execution": {"facts": [], "operations": {"O": {"outcome": "submitted"}}}}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            doc = SimpleNamespace(root=root, path=root / "log.md")
            bridge.scope.return_value = doc, run
            with (
                patch.object(herdr_bridge.unified.state, "directory", return_value=root / "state"),
                patch("logbook_cli.services.workflow_pairs.guard_structural_write"),
                patch.object(herdr_bridge.task_coordination, "show_snapshot", return_value={}),
                patch.object(herdr_bridge.captain_handoff, "admission") as admission,
                herdr_bridge.unified.writer(root, doc.path),
            ):
                result = bridge.operate("wait")
                self.assertEqual(result["operation"]["outcome"], "submitted")
                admission.assert_not_called()

    def test_client_wait_polls_short_requests_and_rejects_overlong_socket(self):
        with (
            patch.object(herdr_bridge, "client_request", side_effect=[
                {"results_for_binding": []}, {"results_for_binding": ["result"]},
            ]) as request,
            patch.object(herdr_bridge.time, "sleep"),
        ):
            self.assertEqual(herdr_bridge.client("/tmp/lb/s", "wait", None),
                             {"results_for_binding": ["result"]})
            self.assertEqual(request.call_count, 2)
            with self.assertRaisesRegex(LbError, "socket path"):
                herdr_bridge.client("/" + "é" * 80, "status", None)
            self.assertEqual(request.call_count, 2)


    def test_wait_ignores_late_legacy_and_other_operation_results(self):
        bridge = self.bridge()
        del bridge.operate
        bridge.task_id, bridge.binding_id, bridge.operation_id = "T", "B", "O"
        bridge.binding = {"assignment_revision": 3}
        run = {"execution": {"facts": [
            {"kind": "business-action", "operation_id": "O", "outcome": "started"},
        ], "operations": {"O": {"outcome": "submitted"}}}}
        bridge.scope.return_value = None, run
        old = {"ref": "old", "provenance": {"source": {"binding_id": "B"}}}
        wrong = {"ref": "earlier", "provenance": {"source": {
            "binding_id": "B", "operation_id": "previous", "assignment_revision": 3, "event_id": "event",
        }}}
        current = {"ref": "current", "provenance": {
            "source": {"binding_id": "B", "operation_id": "O",
                       "assignment_revision": 3, "event_id": "event"},
            "native_evidence": {"result_sha256": "result", "reply_sha256": "reply"},
        }}
        with patch.object(herdr_bridge.task_coordination, "show_snapshot", return_value={
            "results": [old, wrong, current],
        }):
            self.assertEqual(bridge.operate("wait")["results_for_binding"], [current])

    def test_expiry_refuses_new_admission_at_deadline(self):
        with patch.object(herdr_bridge.time, "monotonic", side_effect=[5, 6]):
            herdr_bridge.require_unexpired(6)
            with self.assertRaisesRegex(LbError, "expired"):
                herdr_bridge.require_unexpired(6)


    def test_cross_run_reservation_waits_for_previous_bridge_result(self):
        bridge = self.bridge()
        bridge.doc = SimpleNamespace(root=Path("/example/new"), path=Path("/example/new/log.md"))
        bridge.identity, bridge.task_id = {"run_id": "new"}, "new-task"
        previous = {"root": "/example/old", "log": "/example/old/log.md",
                    "identity": {"run_id": "old"}, "task_id": "old-task"}
        runtime = {"result_sources": {}}
        run = {"identity": previous["identity"], "execution": {
            "tasks": {"old-task": runtime},
            "operations": {"old-operation": {
                "outcome": "submitted", "request": {
                    "task_id": "old-task", "binding_id": "B", "delivery": "herdr_claim",
                },
                "herdr_pickup": {"started": {"turn_id": "native"}},
            }},
        }}
        import json
        with (
            patch.object(herdr_bridge.captain_handoff, "trusted_file", return_value=json.dumps(previous)),
            patch.object(herdr_bridge, "read_document", return_value=bridge.doc),
            patch.object(herdr_bridge.unified, "locate", return_value=(None, run)),
            patch.object(herdr_bridge.captain_handoff, "save") as save,
        ):
            with self.assertRaisesRegex(LbError, "unsettled pickup"):
                herdr_bridge.reserve_target(Path("/example"), "session", bridge)
            save.assert_not_called()
            runtime["result_sources"]["artifact"] = {
                "source": {"operation_id": "old-operation", "binding_id": "B"},
                "native_evidence": {"reply_sha256": "proof"},
            }
            herdr_bridge.reserve_target(Path("/example"), "session", bridge)
            save.assert_called_once()
