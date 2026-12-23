import unittest

from logbook_cli import execution_facts, unified
from logbook_cli.services.ownership import explain


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        self.source = {"kind": "runtime_observation", "ref": "fixture"}
        owner = {
            "id": "o",
            "kind": "ownership",
            "owner": "captain",
            "source": self.source,
            "conflicts": False,
            "settled": True,
        }
        release = {
            "id": "r",
            "kind": "delegation-release",
            "scope": "task",
            "task_id": "A",
            "recipient": "worker",
        }
        binding = {
            "session_id": "current",
            "subject": {"kind": "agent", "subject_id": "worker"},
            "assignment_revision": 1,
        }
        self.runtime = {
            "execution_bindings": {"b": binding},
            "current_binding_id": "b",
            "assignee": binding["subject"],
            "assignment_revision": 1,
        }
        self.op = {
            "id": "op",
            "outcome": "submitted",
            "request": {
                "task_id": "A",
                "release_id": "r",
                "recipient": "worker",
                "binding_id": "b",
                "session_id": "current",
                "binding_digest": unified.digest(binding),
            },
        }
        self.facts = [{"id": "t", "kind": "takeover"}, owner, release]
        self.records = {
            "facts": self.facts,
            "tasks": {"A": self.runtime},
            "operations": {"op": self.op},
        }

    def observe(self, *names):
        fact = {
            "kind": "handoff",
            "id": str(len(self.facts)),
            "release_id": "r",
            "operation_id": "op",
        }
        for key, value in execution_facts.HANDOFF_TARGETS.items():
            fact[key] = {
                "status": value if key in names else "unknown",
                "source": self.source,
            }
        self.facts.append(fact)
        return fact

    def test_partial_reports_accumulate_without_granting_permission(self):
        for count, name in enumerate(reversed(execution_facts.HANDOFF_TARGETS)):
            self.observe(name)
            projected, summary, decision = explain(self.records, "A", None)
            self.assertEqual(len(summary["missing"]), 3 - count)
            self.assertEqual(projected["reported_owner"], "captain")
        self.assertEqual(decision, "record_consolidated_handoff")
        self.observe(*execution_facts.HANDOFF_TARGETS)
        self.assertEqual(explain(self.records, "A", None)[2], "handed_back")
        self.assertEqual(explain(self.records, "B", None)[2], "retain_takeover")

    def test_unknown_delivery_and_wrong_binding_never_transfer(self):
        self.observe(*execution_facts.HANDOFF_TARGETS)
        self.op["outcome"] = "unknown"
        self.assertEqual(
            explain(self.records, "A", None)[2], "reconcile_original_operation"
        )
        self.op["outcome"] = "submitted"
        self.runtime["current_binding_id"] = "other"
        projected, summary, _ = explain(self.records, "A", None)
        self.assertFalse(projected["handoff_reported_complete"])
        self.assertEqual(summary["excluded"][0]["reason"], "old_binding")

    def test_wrong_operation_and_release(self):
        for field, reason in [
            ("operation_id", "operation_mismatch"),
            ("release_id", "release_mismatch"),
        ]:
            self.observe(*execution_facts.HANDOFF_TARGETS)[field] = "old"
            _, summary, _ = explain(self.records, "A", None)
            self.assertEqual(summary["excluded"][-1]["reason"], reason)
            self.assertEqual(len(summary["missing"]), 4)

    def test_conflict_supersedes_positive_signal(self):
        self.observe(*execution_facts.HANDOFF_TARGETS)
        self.observe()["ownership"]["status"] = "conflict"
        projected, summary, _ = explain(self.records, "A", None)
        self.assertEqual(summary["missing"], ["ownership"])
        self.assertEqual(projected["reported_owner"], "unknown")
