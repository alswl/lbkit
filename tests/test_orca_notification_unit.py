import json
import shlex
import tempfile
import unittest
from pathlib import Path

from logbook_cli.adapters import orca
from logbook_cli.document import LbError


class OrcaNotificationTest(unittest.TestCase):
    def test_shell_command_contains_only_notice_and_uses_native_caller(self):
        command = orca.notification_command(
            "/Example Application/bin/orca", "term_example", "notice",
            "/private directory/receipt", "/private directory/sender",
        )
        shell, flag, script = shlex.split(command)
        self.assertEqual((shell, flag), ("/bin/sh", "-c"))
        self.assertIn('test -n "$ORCA_TERMINAL_HANDLE"', script)
        send_tokens = shlex.split(script.partition("exec ")[2])
        self.assertEqual(send_tokens[:3], ["/Example Application/bin/orca", "orchestration", "send"])
        self.assertNotIn("--from", send_tokens)
        i = send_tokens.index("--body")
        self.assertTrue(send_tokens[i + 1].startswith("lb-orca-notice notice\n"))

    def test_receipt_requires_original_sender_and_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "sender").write_text("term_original")
            (path / "receipt").write_text(json.dumps({
                "ok": True, "_meta": {"runtimeId": "instance"},
                "result": {"message": {"id": "message"}},
            }))
            origin = {"sender_handle": "term_original", "runtime_id": "instance"}
            self.assertEqual(orca.notification_receipt("notice", path, origin), {
                "message_id": "message", "sender_handle": "term_original", "notice": "notice",
            })
            with self.assertRaisesRegex(LbError, "unknown"):
                orca.notification_receipt("notice", path, origin | {"runtime_id": "other"})
            with self.assertRaisesRegex(LbError, "unknown"):
                orca.notification_receipt("notice", path, origin | {"sender_handle": "term_other"})
            (path / "receipt").write_text("partial")
            with self.assertRaisesRegex(LbError, "unknown"):
                orca.notification_receipt("notice", path, origin)


    def test_resume_shell_contains_no_notice_or_challenge(self):
        command = orca.notification_command(
            "/Example/bin/orca", "term_example", "secret-notice",
            "/example/receipt", "/example/sender", resume=True,
        )
        self.assertNotIn("secret-notice", command)
        self.assertNotIn("--from", command)
        self.assertIn("Continue the prepared lb operation", command)
