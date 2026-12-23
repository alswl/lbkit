import unittest
from contextlib import nullcontext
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
        bridge.binding, bridge.message, bridge.digest = {"session_id": "native"}, "/example/file", "sha"
        bridge.scope.return_value = (None, {"identity": {}, "execution": {}})
        with (
            patch.object(herdr_bridge.captain_handoff, "admission", return_value=nullcontext()) as admit,
            patch.object(herdr_bridge.task_coordination, "inspect", return_value={
                "observation": {"observation_token": "obs"},
            }),
            patch.object(herdr_bridge.transport, "send_task", return_value=Mock(code=0, value={"ok": True})) as send,
        ):
            self.assertEqual(bridge.operate("send"), {"ok": True})
            self.assertEqual(send.call_args.args[:5], ("/example", "log.md", "T", "B", "O"))
            self.assertEqual(send.call_args.kwargs, {"message_sha256": "sha"})
            admit.assert_called_once_with(track_delivery=True)
