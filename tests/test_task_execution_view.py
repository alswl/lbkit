import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from logbook_cli import state, unified
from logbook_cli.services import tasks
from logbook_cli.services.task_execution_view import (
    confirmations,
    execution_row,
    overview,
)


class TaskExecutionViewTests(unittest.TestCase):
    def test_discovery_keeps_rows_when_run_state_cannot_be_read(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            log = root / "projects/example/docs/log.md"
            log.parent.mkdir(parents=True)
            log.write_text(
                "# Example\n\n## Stage 01 Delivery\n\n- [/] Investigate @example\n"
            )
            run_dir = state.directory(log, root)
            run_dir.mkdir()
            (run_dir / "run.json").write_text("{ bad state")

            for selector in (None, str(log.relative_to(root))):
                result = tasks.list_tasks(
                    str(root),
                    selector,
                    "projects",
                    None,
                    None,
                    False,
                    True,
                )
                self.assertEqual(len(result.value), 1)
                row = result.value[0]
                self.assertEqual(row["status"], "active")
                self.assertEqual(row["execution"]["status"], "read_failed")
                self.assertIsNone(row["execution"]["run_coordinator"])

    def test_current_binding_requires_matching_business_start(self):
        assignee = {"subject_id": "example-sailor", "kind": "sailor"}
        binding = {
            "id": "binding",
            "machine": "local",
            "session_id": "session",
            "adapter": "herdr",
            "runtime_locator": {"pane_id": "pane"},
            "basis": "native binding",
            "observed_at": "2026-01-01T00:00:00Z",
            "work_context": {"working_directory": "/example/business"},
            "subject": assignee,
        }
        row = {"id": "T1", "human": False}
        records = {
            "tasks": {
                "T1": {
                    "assignee": assignee,
                    "assignment_history": [{"basis": "assignment"}],
                    "execution_bindings": {"binding": binding},
                    "current_binding_id": "binding",
                },
            },
            "facts": [
                {
                    "kind": "business-action",
                    "operation_id": "send",
                    "outcome": "started",
                    "source": {"kind": "runtime_observation"},
                }
            ],
            "operations": {
                "send": {
                    "outcome": "submitted",
                    "request": {
                        "task_id": "T1",
                        "binding_id": "binding",
                        "session_id": "former-session",
                        "binding_digest": unified.digest(binding),
                    },
                }
            },
        }

        pending = execution_row(row, records, confirmations(records))
        self.assertEqual(pending["status"], "unconfirmed")
        self.assertEqual(pending["assignee"], assignee)
        self.assertIsNone(pending["executor"])
        self.assertEqual(pending["start_status"], "not_observed")
        self.assertEqual(
            pending["binding"]["machine_evidence"]["kind"], "relative_local"
        )
        self.assertIsNone(pending["binding"]["machine_evidence"]["machine_id"])

        records["operations"]["send"]["request"]["session_id"] = "session"
        records["operations"]["send"]["dispatch_sequence"] = 1
        records["operations"]["send"]["binding_evidence"] = {
            "machine_id": "a" * 64,
            "kind": "host_fingerprint",
            "verified_at": "2026-01-01T01:00:00Z",
        }
        started = execution_row(row, records, confirmations(records))
        self.assertEqual(started["status"], "confirmed")
        self.assertEqual(started["executor"], assignee)
        self.assertEqual(started["start_status"], "started")
        self.assertEqual(started["executor_machine"]["machine_id"], "a" * 64)
        self.assertEqual(
            started["binding"]["work_context"]["working_directory"], "/example/business"
        )

        records["operations"]["new-send"] = {
            "outcome": "submitted",
            "request": records["operations"]["send"]["request"],
            "dispatch_sequence": 2,
        }
        latest = execution_row(row, records, confirmations(records))
        self.assertEqual(latest["status"], "unconfirmed")
        self.assertEqual(latest["confirmation"]["operation_id"], "new-send")
        self.assertIsNone(latest["executor"])

    def test_overview_counts_deduplicated_rows_by_executor_and_evidence(self):
        row = {"id": "T1", "human": False, "path": "example.md", "status": "active"}
        known = row | {
            "execution": {
                "run_id": "run",
                "status": "confirmed",
                "executor": {"kind": "agent", "subject_id": "worker"},
                "executor_machine": {
                    "kind": "herdr_profile",
                    "machine_id": "profile-1",
                },
            }
        }
        missing = row | {
            "path": "alternate.md",
            "execution": {
                "run_id": None,
                "status": "read_failed",
                "executor": None,
                "executor_machine": None,
            },
        }
        result = overview([known, known, missing])
        self.assertEqual(len(result["tasks"]), 2)
        self.assertEqual(result["groups"][0]["machine_id"], "profile-1")
        self.assertEqual(result["groups"][0]["task_indexes"], [0])
        self.assertEqual(
            result["attention"],
            [
                {
                    "task_index": 1,
                    "reasons": ["read_failed", "active_without_executor"],
                },
            ],
        )

    def test_missing_and_unreadable_execution_remain_distinct(self):
        row = {"id": "T1", "human": False}
        self.assertEqual(execution_row(row, {}, {})["status"], "unassigned")
        self.assertEqual(
            execution_row(row, {}, {}, unavailable=True)["status"], "read_failed"
        )
        self.assertEqual(
            execution_row({**row, "human": True}, {}, {}, unavailable=True)["status"],
            "human",
        )
