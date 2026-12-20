import unittest
from unittest.mock import patch

from logbook_cli.document import LbError
from logbook_cli.services import recovery, task_coordination
from logbook_cli.services.task_execution_view import confirmations


class RecoveryTests(unittest.TestCase):
    def action(self, **fields):
        return recovery.next_action(
            {
                "operations": [],
                "answers": [],
                "events": [],
                "session": "unknown",
                "human": False,
                "held": False,
                "status": "active",
                "reconcile": False,
                "handoff": {"conflict": False, "release_id": None},
                **fields,
            }
        )

    def test_four_states_and_exit(self):
        self.assertEqual(self.action(session="working"), "resume_observation")
        event = {"kind": "settled", "current": True, "handling": "pending"}
        self.assertEqual(self.action(events=[event]), "retrieve_and_verify")
        self.assertEqual(
            self.action(operations=[{"outcome": "unknown"}], session="working"),
            "reconcile_original_operation",
        )
        self.assertEqual(self.action(human=True), "await_decision")
        self.assertEqual(self.action(session="exited"), "check_artifacts")
        self.assertEqual(self.action(session="idle"), "verify_session")

    def test_answer_and_pause_survive_restart(self):
        for status in ("submitted", "unknown"):
            self.assertEqual(
                self.action(answers=[{"status": status}]), "reconcile_original_answer"
            )
        self.assertEqual(self.action(held=True, session="working"), "await_decision")
        self.assertEqual(self.action(reconcile=True), "reconcile_business_start")

    def test_late_reply_and_ambiguous_native_identity(self):
        old = {"session_id": "past"}
        binding = {"native": old, "id": "prior", "current": False}
        row = {"bindings": [binding], "events": []}
        monitor = {
            "events": [
                {
                    "id": "reply",
                    "handling": "pending",
                    "observation": {
                        "binding": old,
                        "kind": "settled",
                        "question": "private",
                    },
                }
            ]
        }
        orphan = {"events": []}
        recovery.attach_monitor([row], monitor, orphan)
        self.assertEqual(self.action(events=row["events"]), "verify_session")
        self.assertNotIn("private", str(row))
        recovery.attach_monitor([row, row], monitor, orphan)
        self.assertEqual(orphan["events"][0]["id"], "reply")

    def test_attempt_order_and_self_check(self):
        op = {"request": {"task_id": "A"}, "outcome": "submitted"}
        records = {"facts": [], "operations": {"x": op, "y": op}}
        self.assertEqual(confirmations(records), {})
        records["operations"]["x"] = op | {"dispatch_sequence": 1}
        records["operations"]["y"] = op | {"dispatch_sequence": 2}
        records["operations"]["check"] = op | {
            "dispatch_sequence": 3,
            "request": {"task_id": "A", "action": "self-check"},
        }
        self.assertEqual(
            next(iter(confirmations(records).values()))["operation_id"], "y"
        )

    def test_remote_failure_never_retries_locally(self):
        with (
            patch(
                "logbook_cli.adapters.herdr.resolve_binding_scope",
                side_effect=LbError("refused"),
            ),
            patch("logbook_cli.adapters.herdr.invoke") as call,
        ):
            self.assertEqual(
                task_coordination.probe_session({"machine": "remote"}), "unknown"
            )
            call.assert_not_called()

    def test_wrong_session_cannot_appear_working(self):
        native = {"machine": "remote", "pane_id": "w1:p1", "server": "one"}
        with (
            patch(
                "logbook_cli.adapters.herdr.resolve_binding_scope",
                return_value=(native, None),
            ),
            patch(
                "logbook_cli.adapters.herdr.invoke",
                side_effect=[{"result": {"pane": {}}}, {"result": {"agent": {}}}],
            ) as call,
            patch(
                "logbook_cli.adapters.herdr.binding_observation",
                return_value={"binding": {}, "state": "working"},
            ),
        ):
            self.assertEqual(
                task_coordination.probe_session(native), "identity_changed"
            )
            self.assertEqual(
                [c.args[:3] for c in call.call_args_list],
                [("remote", "pane", "get"), ("remote", "agent", "get")],
            )
