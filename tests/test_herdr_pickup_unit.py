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
            binding = {"id": "B", "assignment_revision": 2, "subject": subject, "machine": "local",
                       "runtime_locator": {"server": "default"}}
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
                turn.side_effect = ["original", "replaced"]
                with self.assertRaisesRegex(LbError, "scope changed"):
                    herdr_pickup.pickup(root, "log.md", "T", "O")
                publish.assert_not_called()
                turn.side_effect = None
                self.assertEqual(herdr_pickup.pickup(root, "log.md", "T", "O")["instruction"], "body")
                with (
                    patch.object(herdr_pickup.run_ownership, "caller", return_value={"server": "default"}),
                    patch.object(herdr_pickup.run_ownership, "require_coordinator"),
                    self.assertRaisesRegex(LbError, "submitted unclaimed"),
                ):
                    herdr_pickup.revoke(
                        root, "log.md", "T", "O", unified.section_token(run, "execution"), "too late",
                    )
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

    def test_revocation_wins_between_native_probe_and_pickup_writer(self):
        root = Path("/example")
        doc = SimpleNamespace(root=root, path=root / "log.md")
        subject = {"kind": "agent", "subject_id": "worker"}
        binding = {"id": "B", "assignment_revision": 2, "subject": subject, "machine": "local",
                   "runtime_locator": {"server": "default"}}
        operation = {
            "id": "O", "outcome": "submitted", "receipt": {"id": "native"},
            "herdr_pickup": {"source": "instruction", "wake_sha256": "digest"},
            "request": {"delivery": "herdr_claim", "run_id": "R", "task_id": "T",
                        "binding_id": "B", "binding_digest": unified.digest(binding)},
        }
        runtime = {"current_binding_id": "B", "assignment_revision": 2,
                   "assignee": subject, "execution_bindings": {"B": binding}}
        run = {"identity": {"run_id": "R"}, "execution": {
            "tasks": {"T": runtime}, "operations": {"O": operation}, "facts": [],
        }}

        def revoke_after_probe(*_):
            herdr_pickup.revoke(
                root, "log.md", "T", "O", unified.section_token(run, "execution"), "superseded",
            )
            return "turn"

        with (
            patch.object(herdr_pickup, "require_synced", return_value=(doc, None)),
            patch.object(unified, "locate", return_value=(None, run)),
            patch.object(unified, "writer", return_value=nullcontext()),
            patch.object(unified, "publish_run") as publish,
            patch.object(herdr_pickup.run_ownership, "caller", return_value={"server": "default"}),
            patch.object(herdr_pickup.run_ownership, "require_coordinator"),
            patch.object(herdr_pickup, "bound_caller", return_value={"pid": 7}),
            patch.object(herdr_pickup, "active_turn", side_effect=revoke_after_probe),
        ):
            with self.assertRaisesRegex(LbError, "was revoked"):
                herdr_pickup.pickup(root, "log.md", "T", "O")
            stored = run["execution"]["operations"]["O"]
            self.assertEqual(stored["receipt"], operation["receipt"])
            self.assertEqual(stored["herdr_pickup"]["revoked"]["basis"], "superseded")
            readiness.require_binding_settled(run["execution"], "T")
            self.assertEqual(run["execution"]["facts"], [])
            with self.assertRaisesRegex(LbError, "was revoked"):
                herdr_pickup.pickup(root, "log.md", "T", "O", recover=True)
            publish.assert_called_once()

    def test_active_turn_must_match_the_operation_wake_digest(self):
        first, digest = herdr_pickup.new_wake()
        second, other_digest = herdr_pickup.new_wake()
        self.assertNotEqual(first, second)
        self.assertNotEqual(digest, other_digest)
        binding = {"session_id": "session", "work_context": {"working_directory": "/workspace"}}
        operation = {"id": "O", "herdr_pickup": {"wake_sha256": digest},
                     "binding_evidence": {"verified_at": "2000-01-01T00:00:00Z"}}
        with patch.object(herdr_pickup.codex_replies, "read_reply", return_value=None) as read:
            with self.assertRaisesRegex(LbError, "active native turn"):
                herdr_pickup.active_turn(binding, operation)
            self.assertEqual(read.call_args.args[3], digest)
        del operation["herdr_pickup"]["wake_sha256"]
        with self.assertRaisesRegex(LbError, "historical"):
            herdr_pickup.active_turn(binding, operation)


    def test_takeover_reservation_skips_only_revoked_bridge_deliveries(self):
        operation = {"outcome": "submitted", "request": {"task_id": "T", "delivery": "herdr_claim"},
                     "herdr_pickup": {}}
        operations = {"old": operation}
        with self.assertRaisesRegex(LbError, "before takeover"):
            readiness.takeover_transition(operations, "new", {"task_id": "T"}, "reserve")
        operation["herdr_pickup"]["revoked"] = {"basis": "cancelled"}
        _, changed = readiness.takeover_transition(operations, "new", {"task_id": "T"}, "reserve")
        self.assertTrue(changed)
        operation["request"].pop("delivery")
        with self.assertRaisesRegex(LbError, "before takeover"):
            readiness.takeover_transition(operations, "new", {"task_id": "T"}, "reserve")


    def test_takeover_uses_same_bridge_result_settlement_rule(self):
        operation = {
            "outcome": "submitted", "request": {"task_id": "T", "binding_id": "B", "delivery": "herdr_claim"},
            "herdr_pickup": {"started": {"turn_id": "native"}},
        }
        operations = {"pickup": operation}
        sources = {"artifact": {
            "source": {"operation_id": "pickup", "binding_id": "replacement"},
            "native_evidence": {"reply_sha256": "proof"},
        }}
        tasks = {"T": {"result_sources": sources}}
        with self.assertRaisesRegex(LbError, "before takeover"):
            readiness.takeover_transition(operations, "new", {"task_id": "T"}, "reserve", tasks=tasks)
        sources["artifact"]["source"]["binding_id"] = "B"
        self.assertTrue(readiness.takeover_transition(
            operations, "new", {"task_id": "T"}, "reserve", tasks=tasks,
        )[1])
