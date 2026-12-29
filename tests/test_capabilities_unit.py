import unittest
from pathlib import Path

from logbook_cli.commands.common import refusal
from logbook_cli.document import parse_text
from logbook_cli.services.capabilities import locate, operations


class CapabilitiesTests(unittest.TestCase):
    def doc(self, prefix="", copies=1):
        root = Path("/example")
        text = (
            prefix
            + "# Example\n## Stage 01 Delivery\n"
            + "- [ ] Inspect @example\n    <!-- lb-task A -->\n" * copies
        )
        doc = parse_text(text.encode(), root / "test.md", root)
        doc.markdown_authority = True
        return doc

    def test_current_and_preview(self):
        self.assertEqual(locate(self.doc(), "A")[0]["line"], 3)
        candidate = locate(self.doc("\n"), "A", preview=True)[0]
        self.assertEqual((candidate["line"], candidate["kind"]), (4, "preview"))
        self.assertEqual(locate(self.doc(copies=2), "A"), (None, "duplicate_identity"))
        self.assertEqual(locate(self.doc(), "B"), (None, "missing_identity"))

    def test_requirements(self):
        doc = self.doc()
        self.assertFalse(operations(doc)["task assign"]["available"])
        doc.sync_status = "synced"
        self.assertTrue(operations(doc)["task assign"]["available"])
        self.assertFalse(operations(doc)["task artifact"]["expect_version"])
        doc.markdown_authority = False
        self.assertTrue(operations(doc)["task artifact"]["expect_version"])
        self.assertTrue(operations(doc)["task record-result"]["available"])
        self.assertFalse(operations(doc)["task result-source"]["available"])

    def test_advertised_version_sources_by_layout(self):
        doc = self.doc()
        for unified, monitoring_context in (
            (True, "agent monitoring context"),
            (False, "agent observation context"),
        ):
            with self.subTest(unified=unified):
                doc.markdown_authority = unified
                methods = operations(doc)
                execution = methods["log execution record"]
                self.assertEqual(execution["context"], "log context")
                self.assertEqual(execution["source"], "execution.version_token")
                monitoring = methods["agent answer submit"]
                self.assertEqual(monitoring["context"], monitoring_context)
                self.assertEqual(monitoring["source"], "version_token")

    def test_recovery_actions(self):
        for message, code in [
            ("version token differs", "version_conflict"),
            ("caller is not the coordinator", "authorization_required"),
            ("unknown delivery", "unknown_delivery"),
        ]:
            gap = refusal(message, 4)
            self.assertEqual(gap["code"], code)
            self.assertFalse(gap["retry_safe"])
            self.assertTrue(gap["clear_when"])

    def test_diagnostics_keep_query_locator(self):
        from types import SimpleNamespace

        from logbook_cli.commands.common import diagnostic_result
        from logbook_cli.services.common import Result

        locator, _ = locate(self.doc(), "A")
        ctx = SimpleNamespace(
            command_path="lb log capabilities",
            params={"log": "test.md", "task_id": "A"},
        )
        value = diagnostic_result(ctx, Result({"locator": locator})).value
        self.assertEqual(value["locator"], locator)
        self.assertEqual(value["diagnostics"]["current"], locator)

    def test_build_refusal_preserves_only_build_evidence(self):
        from types import SimpleNamespace

        from logbook_cli.bootstrap import CliIdentity
        from logbook_cli.commands.common import diagnostic_result
        from logbook_cli.services.common import Result
        from logbook_cli.services.transport import BuildRefusal

        sender = CliIdentity("1.2.3", "a" * 64)
        ctx = SimpleNamespace(params={}, meta={})
        for digest, expected in (("b" * 64, "build_mismatch"), (None, "build_unknown")):
            with self.subTest(digest=digest):
                recipient = CliIdentity(sender.version, digest)
                error = BuildRefusal(sender, recipient)
                result = diagnostic_result(ctx, Result({"error": "refused"}, error.code), error)
                gap = result.value["diagnostics"]["refusal"]
                self.assertEqual(result.code, 4)
                self.assertEqual(gap["code"], expected)
                self.assertEqual(gap["sender"], sender._asdict())
                self.assertEqual(gap["recipient"], recipient._asdict())
                self.assertFalse(gap["retry_safe"])
                self.assertEqual(gap["next_action"], "verify_launcher_builds")
