import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from logbook_cli import unified
from logbook_cli.document import LbError
from logbook_cli.services import orca_delivery
from logbook_cli.storage import WriterBusy


class OrcaWaitWriterTest(unittest.TestCase):
    def test_submitted_wait_observes_claim_while_writer_is_held(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            doc = SimpleNamespace(root=root, path=root / "log.md")
            operation = {
                "outcome": "submitted", "request": {"session_id": "session"},
                "notification": {"notice": "notice"}, "claim": {"started": None},
            }
            run = {"identity": {}, "execution": {"operations": {"op": operation}}}
            token = unified.section_token(run, "execution")
            polling, claimed = Event(), Event()

            def sleep(_):
                polling.set()
                if not claimed.wait(2):
                    self.fail("claim did not progress")

            with (
                patch.object(orca_delivery, "read_document", return_value=doc),
                patch.object(unified, "locate", return_value=(root / "run.json", run)),
                patch.object(unified.state, "directory", return_value=root / "state"),
                patch("logbook_cli.services.workflow_pairs.guard_structural_write"),
                patch.object(orca_delivery.run_ownership, "require_coordinator"),
                patch.object(orca_delivery.orca_claim, "current_binding"),
                patch.object(orca_delivery, "resume_cleanup", return_value={}),
                patch.object(orca_delivery.time, "sleep", side_effect=sleep),
                ThreadPoolExecutor(max_workers=1) as pool,
            ):
                with unified.writer(root, doc.path):
                    task = pool.submit(
                        orca_delivery.wait_notification, root, "log.md", "op",
                        token, 3, False, business="started",
                    )
                    self.assertTrue(polling.wait(2), "read-only wait could not poll with held writer")
                    operation["claim"]["started"] = {"position": 1}
                    claimed.set()
                    self.assertEqual(task.result(timeout=2).value["business_status"], "started")


    def test_receipt_recovery_is_idempotent_and_rechecks_authority(self):
        root = Path("/example")
        doc = SimpleNamespace(root=root, path=root / "log.md")
        expected = {"outcome": "unknown", "request": {}, "notification": {"notice": "notice"}}
        run = {"identity": {}, "execution": {"operations": {"op": expected}}}
        from contextlib import nullcontext
        receipt = {"message_id": "message"}
        with (
            patch.object(unified, "writer", return_value=nullcontext()),
            patch.object(unified, "locate", return_value=(root / "run.json", run)),
            patch.object(unified, "publish_run") as publish,
            patch.object(orca_delivery.run_ownership, "require_coordinator") as authority,
        ):
            _, submitted = orca_delivery.recover_receipt(doc, "op", expected, receipt)
            self.assertEqual(submitted["receipt"], receipt)
            self.assertEqual(orca_delivery.recover_receipt(doc, "op", expected, receipt)[1], submitted)
            publish.assert_called_once()
            self.assertEqual(authority.call_count, 2)
            authority.side_effect = LbError("refused coordinator", 4)
            with self.assertRaisesRegex(LbError, "refused coordinator"):
                orca_delivery.recover_receipt(doc, "op", expected, receipt)
            publish.assert_called_once()

    def test_retry_writer_retries_admission_without_repeating_body(self):
        from contextlib import contextmanager

        attempts = []

        @contextmanager
        def writer(*_):
            attempts.append("enter")
            if len(attempts) == 1:
                raise WriterBusy("before write")
            yield

        with patch.object(unified, "writer", side_effect=writer):
            with self.assertRaisesRegex(WriterBusy, "from body"):
                with unified.retry_writer(Path("/example"), Path("/example/log.md")):
                    raise WriterBusy("from body")
        self.assertEqual(attempts, ["enter", "enter"])


    def test_interrupted_sender_is_reconciled_from_original_receipt_without_resend(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            doc = SimpleNamespace(root=root, path=root / "log.md")
            notice = "12345678-1234-1234-1234-123456789abc"
            scratch = root / ("orca-notice-" + notice)
            scratch.mkdir(mode=0o700)
            (scratch / "origin").write_text(json.dumps({
                "sender_handle": "term_original", "runtime_id": "instance",
            }))
            (scratch / "sender").write_text("term_original")
            (scratch / "receipt").write_text(json.dumps({
                "ok": True, "_meta": {"runtimeId": "instance"},
                "result": {"message": {"id": "original"}},
            }))
            operation = {"id": "op", "request": {}, "notification": {"notice": notice},
                         "outcome": "unknown", "claim": {}}
            run = {"identity": {}, "execution": {"operations": {"op": operation}}}
            from contextlib import nullcontext
            with (
                patch.object(orca_delivery, "read_document", return_value=doc),
                patch.object(unified, "locate", return_value=(root / "run.json", run)),
                patch.object(unified, "writer", return_value=nullcontext()),
                patch.object(unified, "publish_run") as publish,
                patch.object(orca_delivery.run_ownership, "require_coordinator"),
                patch.object(orca_delivery.captain_handoff, "authority", return_value=root),
                patch.object(orca_delivery.orca, "notification") as send,
            ):
                result = orca_delivery.wait_notification(
                    root, "log.md", "op", unified.section_token(run, "execution"), 1, False,
                )
                self.assertEqual(result.value["operation"]["receipt"]["message_id"], "original")
                publish.assert_called_once()
                send.assert_not_called()
