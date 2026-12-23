import tempfile
import unittest
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from logbook_cli import unified
from logbook_cli.document import LbError
from logbook_cli.services import herdr_pickup, readiness


class HerdrPickupTest(unittest.TestCase):
    def test_non_native_result_capability_is_refused(self):
        binding = {"machine": "local", "session_id": "session",
                   "work_context": {"working_directory": "/workspace"}}
        with patch.object(herdr_pickup.codex_replies, "read_reply", return_value=None):
            with self.assertRaisesRegex(LbError, "lacks verified"):
                herdr_pickup.probe(binding)

    def test_copied_environment_does_not_authorize_replacement_session(self):
        locator = {"server": "default", "workspace_id": "W", "tab_id": "T", "pane_id": "P"}
        binding = {"machine": "local", "session_id": "original", "runtime_locator": locator}
        with patch.object(herdr_pickup.run_ownership, "caller", return_value=locator | {
            "runtime": "codex", "session_id": "replacement",
        }):
            with self.assertRaisesRegex(LbError, "not the bound"):
                herdr_pickup.bound_caller(binding)

    def test_pickup_recovery_requires_original_peer_and_turn_and_writes_only_once(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root / "instruction").write_text("body")
            doc = SimpleNamespace(root=root, path=root / "log.md")
            subject = {"kind": "agent", "subject_id": "worker"}
            binding = {"id": "B", "assignment_revision": 2, "subject": subject}
            runtime = {"current_binding_id": "B", "assignment_revision": 2,
                       "assignee": subject, "execution_bindings": {"B": binding}}
            operation = {
                "id": "O", "outcome": "submitted", "herdr_pickup": {"source": "instruction"},
                "request": {"delivery": "herdr_claim", "run_id": "R", "task_id": "T",
                            "binding_id": "B", "binding_digest": unified.digest(binding),
                            "message_digest": sha256(b"body").hexdigest()},
            }
            run = {"identity": {"run_id": "R"}, "execution": {
                "tasks": {"T": runtime}, "operations": {"O": operation}, "facts": [],
            }}
            with (
                patch.object(herdr_pickup, "require_synced", return_value=(doc, None)),
                patch.object(unified, "locate", return_value=(None, run)),
                patch.object(unified, "writer", return_value=nullcontext()),
                patch.object(unified, "publish_run") as publish,
                patch.object(herdr_pickup, "bound_caller", return_value={"pid": 7}) as peer,
                patch.object(herdr_pickup, "active_turn", return_value="original") as turn,
                patch.object(herdr_pickup.orca_claim, "require_actionable"),
                patch.object(herdr_pickup.execution, "require_delegation"),
            ):
                self.assertEqual(herdr_pickup.pickup(root, "log.md", "T", "O")["instruction"], "body")
                self.assertTrue(readiness.unsettled_herdr_pickup(run["execution"], "T"))
                self.assertTrue(herdr_pickup.pickup(root, "log.md", "T", "O", recover=True)["recovered"])
                with self.assertRaises(LbError):
                    herdr_pickup.pickup(root, "log.md", "T", "O")
                turn.return_value = "unrelated"
                with self.assertRaises(LbError):
                    herdr_pickup.pickup(root, "log.md", "T", "O", recover=True)
                turn.return_value = "original"
                peer.return_value = {"pid": 9}
                with self.assertRaises(LbError):
                    herdr_pickup.pickup(root, "log.md", "T", "O", recover=True)
                publish.assert_called_once()
                self.assertEqual(len(run["execution"]["facts"]), 1)
