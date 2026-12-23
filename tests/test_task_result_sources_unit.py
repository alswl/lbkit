import unittest

from logbook_cli.document import LbError
from logbook_cli.services.task_coordination import result_value


class ResultSourceTests(unittest.TestCase):
    def test_original_binding_and_replay(self):
        runtime = {"execution_bindings": {"old": {}}, "result_sources": {}}
        payload = {
            "ref": "result.txt",
            "source": {"binding_id": "old"},
            "observed_at": "2026-11-15T00:00:00Z",
        }
        result_value(runtime, ["result.txt"], payload)
        result_value(runtime, ["result.txt"], payload)
        self.assertIsNone(runtime["result_sources"]["result.txt"]["version_ref"])
        self.assertEqual(len(runtime["result_sources"]), 1)

    def test_cross_task_and_missing_ref_rejected(self):
        runtime = {"execution_bindings": {}, "result_sources": {}}
        with self.assertRaises(LbError):
            result_value(
                runtime,
                ["a"],
                {
                    "ref": "a",
                    "source": {"binding_id": "foreign"},
                    "observed_at": "2026-11-15T00:00:00Z",
                },
            )
        with self.assertRaises(LbError):
            result_value(
                runtime,
                [],
                {
                    "ref": "a",
                    "source": {
                        "kind": "human",
                        "subject_id": "reviewer",
                        "basis": "reported",
                    },
                    "observed_at": "2026-11-15T00:00:00Z",
                },
            )


class RecoveryTests(unittest.TestCase):
    def test_resume_after_artifact_and_after_source(self):
        from logbook_cli.services.result_status import steps_for

        def pending(*states):
            return [
                s["operation"]
                for s in steps_for(True, *states, [])
                if s["state"] != "satisfied"
            ]

        self.assertEqual(pending(True, False, False, False)[0], "log sync-state")
        self.assertEqual(pending(True, True, False, False)[0], "task result-source")
        self.assertEqual(pending(True, True, True, False)[0], "task complete")
        self.assertEqual(pending(True, False, True, True), ["log sync-state"])
        self.assertEqual(pending(True, True, True, True), [])

    def test_failure_is_scoped_and_redacted(self):
        from logbook_cli.services.step_receipts import validate

        scope = {
            "run_id": "example",
            "task_id": "T1",
            "log_path": "test.md",
            "ref": "file",
        }
        receipt = {
            "scope": scope,
            "step": "task result-source",
            "failure": "version_conflict",
            "source": "lb",
        }
        self.assertEqual(validate(receipt, scope), receipt)
        for key in scope:
            with self.assertRaises(LbError):
                validate(receipt, scope | {key: "other"})
        with self.assertRaises(LbError):
            validate(receipt | {"failure": "private raw message"}, scope)

    def test_missing_receipt_is_unknown(self):
        from logbook_cli.services.step_receipts import read_failure

        self.assertIsNone(read_failure(None, None, {}))
