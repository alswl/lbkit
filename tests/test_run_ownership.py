import unittest
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from logbook_cli import unified
from logbook_cli.document import LbError
from logbook_cli.services import run_ownership as owner


def identity(session="session-a"):
    return {
        "machine_id": "1" * 64,
        "server": "server",
        "socket": "/tmp/example.sock",
        "workspace_id": "workspace",
        "tab_id": "tab",
        "pane_id": "pane",
        "session_id": session,
        "runtime": "agent",
    }


class RunOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.doc = SimpleNamespace(
            markdown_authority=True, root=Path("/example"), path=Path("/example/log.md")
        )
        self.run = {
            "identity": {"run_id": "example", "log_path": "log.md"},
            "execution": {
                "operations": {},
                "facts": [],
                "tasks": {"T1": {"assignee": "example"}},
            },
        }
        self.recipient = identity()
        self.locked = False
        self.writes = 0
        for obj, attr, side_effect in (
            (unified, "writer", self.writer),
            (unified, "locate", self.locate),
            (unified, "publish", self.publish),
            (owner, "caller", lambda **_: self.recipient),
        ):
            self.enterContext(patch.object(obj, attr, side_effect=side_effect))
        self.enterContext(patch.object(owner, "load", return_value=self.doc))
        self.enterContext(
            patch.object(owner, "transport_fence", return_value=nullcontext())
        )
        self.enterContext(patch.object(owner.state, "section", return_value="log.md"))
        self.verify = self.enterContext(
            patch("logbook_cli.services.task_authority.verify", return_value="a" * 64)
        )

    @contextmanager
    def writer(self, root, log, dry_run):
        self.locked = not dry_run
        try:
            yield
        finally:
            self.locked = False

    def locate(self, *_args, **_kwargs):
        return Path("/example/lb/run.json"), deepcopy(self.run)

    def publish(self, _path, value):
        self.assertTrue(self.locked)
        self.run = value
        self.writes += 1

    def token(self):
        return unified.section_token(self.run, "execution")

    def change(
        self, *, transfer=False, token=None, dry_run=False, signature="test.sig"
    ):
        return owner.change(
            str(self.doc.root),
            str(self.doc.path),
            token or self.token(),
            "approved handoff",
            signature,
            dry_run,
            transfer=transfer,
        )

    def test_claim_and_transfer_compare_versions_and_preserve_assignments(self):
        first_version = self.token()
        first = self.change()
        self.assertEqual(first["run_coordinator"]["current"]["term"], 1)
        self.recipient = identity("session-b")
        with self.assertRaisesRegex(LbError, "version conflict"):
            self.change(token=first_version)
        with self.assertRaisesRegex(LbError, "already claimed"):
            self.change()
        moved = self.change(transfer=True)
        history = moved["run_coordinator"]["history"]
        self.assertEqual([event["term"] for event in history], [1, 2])
        self.assertEqual(history[0]["coordinator"], identity())
        self.assertEqual(history[1]["coordinator"], self.recipient)
        self.assertEqual(
            self.run["execution"]["tasks"], {"T1": {"assignee": "example"}}
        )
        self.assertEqual(self.writes, 2)
        self.assertEqual(self.verify.call_args.kwargs["namespace"], owner.NAMESPACE)

        self.recipient = identity()
        with self.assertRaisesRegex(LbError, "not the current"):
            owner.require_coordinator(self.run)

    def test_first_claim_can_reconcile_only_a_released_unsigned_generation(self):
        from logbook_cli import observation

        self.run["monitoring"] = {
            "events": [], "targets": [], "cursors": [], "answers": [],
            "inbox": {"state": "failed", "scope": {"coordinator": None, "run_id": "example"},
                      "generation": 5, "endpoint": None, "established": False},
        }
        with patch.object(observation, "listener_lock", side_effect=LbError("listener_busy")):
            with self.assertRaisesRegex(LbError, "listener_busy"):
                self.change()
        self.verify.assert_not_called()
        with patch.object(observation, "listener_lock", return_value=nullcontext()):
            preview = self.change(dry_run=True, signature=None)
            self.assertIn('"abandoned_inbox"', preview["signing_payload"])
            self.assertEqual(self.run["monitoring"]["inbox"]["state"], "failed")
            self.change()
        self.assertEqual(self.run["monitoring"]["inbox"]["state"], "stopped")
        self.assertEqual(self.run["monitoring"]["inbox"]["reason"], "reconciled_before_claim")
        self.assertEqual(self.run["monitoring"]["inbox"]["generation"], 5)

    def test_first_claim_retires_released_full_legacy_inbox_without_removing_events(
        self,
    ):
        from logbook_cli import observation, wait_state

        targets = [{"binding": {"pane_id": f"worker-{n}"}} for n in range(3)]
        old_event = {
            "id": "original",
            "handling": "resolved",
            "observation": {
                "event_id": "original",
                "binding": targets[0]["binding"],
                "kind": "settled",
            },
        }
        self.run["monitoring"] = {
            "id": "old-observation",
            "events": [old_event],
            "targets": targets,
            "cursors": [wait_state.initial(target) for target in targets],
            "answers": [],
            "inbox": {
                "state": "ready",
                "reason": "listener_ready",
                "scope": {"coordinator": None, "run_id": "example"},
                "generation": 5,
                "revision": 1,
                "epoch": 5,
                "endpoint": "/example/control",
                "established": True,
                "deadline_at": "2020-01-01T00:00:00Z",
            },
        }
        with (
            patch.object(observation, "listener_lock", return_value=nullcontext(7)),
            patch.object(observation, "EVENT_LIMIT", 1),
        ):
            self.change()
        monitoring = self.run["monitoring"]
        self.assertEqual(monitoring["events"], [old_event])
        self.assertEqual(monitoring["inbox"]["state"], "stopped")
        self.assertEqual(monitoring["saturated_exit"]["due_at"], "2020-01-01T00:00:00Z")
        self.assertEqual(len(monitoring["saturated_exit"]["positions"]), 3)

    def test_native_host_fence_is_rechecked_after_signature_verification(self):
        from unittest.mock import Mock

        check = Mock(side_effect=[None, LbError("Protected Codex native thread ended")])
        with self.assertRaisesRegex(LbError, "thread ended"):
            owner.change(
                str(self.doc.root),
                str(self.doc.path),
                self.token(),
                "approved handoff",
                "fixture.sig",
                False,
                transfer=False,
                verify_host=check,
            )
        self.verify.assert_called_once()
        self.assertEqual(check.call_count, 2)
        self.assertEqual(self.writes, 0)

    def test_unsigned_preview_and_write_refusal(self):
        preview = self.change(dry_run=True, signature=None)
        self.assertIn(self.token(), preview["signing_payload"])
        self.assertIn("session-a", preview["signing_payload"])
        with self.assertRaisesRegex(LbError, "signature is required"):
            self.change(signature=None)
        self.verify.assert_not_called()
        self.assertEqual(self.writes, 0)

    def test_unknown_and_unconfirmed_send_block_transfer(self):
        self.change()
        self.recipient = identity("session-b")
        operations = self.run["execution"]["operations"]
        operations["send"] = {"outcome": "unknown", "request": {"task_id": "T1"}}
        with self.assertRaisesRegex(LbError, "unknown delivery"):
            self.change(transfer=True)
        operations["send"]["outcome"] = "submitted"
        with self.assertRaisesRegex(LbError, "pending business"):
            self.change(transfer=True)
        self.assertEqual(self.writes, 1)


    def test_revoked_unclaimed_bridge_delivery_allows_transfer(self):
        self.change()
        self.recipient = identity("session-b")
        operation = {
            "outcome": "submitted", "receipt": {"id": "native"},
            "request": {"task_id": "T1", "delivery": "herdr_claim"},
            "herdr_pickup": {"source": "instruction"},
        }
        self.run["execution"]["operations"]["wake"] = operation
        with self.assertRaisesRegex(LbError, "pending business"):
            self.change(transfer=True)
        operation["herdr_pickup"]["revoked"] = {"basis": "cancelled by coordinator"}
        self.change(transfer=True)
        self.assertEqual(self.writes, 2)
        self.assertEqual(operation["receipt"], {"id": "native"})
        self.assertEqual(operation["outcome"], "submitted")


    def test_started_bridge_blocks_transfer_until_its_result_is_registered(self):
        self.change()
        self.recipient = identity("session-b")
        ex = self.run["execution"]
        # The blocker is not restricted to a particular Task or bridge listener.
        ex["operations"]["wake"] = {
            "outcome": "submitted", "request": {
                "task_id": "other-task", "binding_id": "B", "delivery": "herdr_claim",
            },
            "herdr_pickup": {"started": {"turn_id": "native"}},
        }
        ex["facts"].append({"kind": "business-action", "operation_id": "wake", "outcome": "started"})
        runtime = ex.setdefault("tasks", {}).setdefault("other-task", {})
        runtime["result_sources"] = {"old": {
            "source": {"operation_id": "earlier", "binding_id": "B"},
            "native_evidence": {"reply_sha256": "old"},
        }}
        with self.assertRaisesRegex(LbError, "pending Herdr bridge results"):
            self.change(transfer=True)
        runtime["result_sources"]["current"] = {
            "source": {"operation_id": "wake", "binding_id": "B"},
            "native_evidence": {"reply_sha256": "new"},
        }
        self.change(transfer=True)
        self.assertEqual(self.writes, 2)

    def test_ordinary_herdr_started_and_submitted_takeover_preserve_transfer_rules(self):
        owner.require_quiescent({
            "facts": [{"kind": "business-action", "operation_id": "herdr", "outcome": "started"}],
            "operations": {
                "herdr": {"outcome": "submitted", "request": {"task_id": "T"}},
                "takeover": {"outcome": "submitted", "provenance": "takeover", "request": {"task_id": "T"}},
            },
        })


class HostIdentityTests(unittest.TestCase):
    def test_owner_change_excludes_native_transport(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            doc = SimpleNamespace(root=root, path=root / "log.md")
            owner.state.directory(doc.path, root).mkdir()
            with owner.transport_fence(doc):
                with self.assertRaisesRegex(LbError, "in flight"):
                    with owner.transport_fence(doc, changing_owner=True):
                        self.fail("ownership change acquired during transport")
            with owner.transport_fence(doc, changing_owner=True):
                with self.assertRaisesRegex(LbError, "in flight"):
                    with owner.transport_fence(doc):
                        self.fail("transport acquired during ownership change")

    def test_wrong_machine_refused_before_looking_up_herdr_session(self):
        with (
            patch.object(owner, "machine_id", return_value="2" * 64),
            patch.object(owner.captain_handoff, "caller") as caller,
        ):
            with self.assertRaisesRegex(LbError, "another machine"):
                owner.caller(expected_machine="1" * 64)
            caller.assert_not_called()

    def test_missing_enrollment_keeps_compatibility(self):
        with patch.object(owner, "caller") as caller:
            owner.require_coordinator({"execution": {}})
            caller.assert_not_called()
