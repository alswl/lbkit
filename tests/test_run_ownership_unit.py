import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from logbook_cli import state, unified
from logbook_cli.document import EXIT_REFUSED, LbError, parse_text
from logbook_cli.services.logbook import run_diagnostics


class RunOwnershipTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.host = Path(scratch.name).resolve()
        self.project = self.host / "projects/demo"
        self.log = self.project / "docs/demo.md"
        self.log.parent.mkdir(parents=True)
        self.log.write_text("# Demo\n")
        self.config = self.project / "mind.yaml"

    def run_file(self, name, main, companions=()):
        old = self.host / "lb" / name
        old.parent.mkdir(exist_ok=True)
        old.write_text(json.dumps({
            "format": unified.FORMAT,
            "identity": {
                "run_id": "a" * 32,
                "log_path": main,
                "document_paths": [main, *companions],
            },
            "documents": {},
            "execution": {"tasks": {}, "operations": {}, "facts": []},
            "monitoring": None,
        }))
        return old

    def test_missing_config_refuses_before_writer_for_both_roots_and_modes(self):
        for root in (self.host, self.project):
            for dry_run in (True, False):
                with (
                    self.subTest(root=root, dry_run=dry_run),
                    patch.object(unified, "initialization_writer") as writer,
                    self.assertRaises(LbError) as error,
                ):
                    unified.initialize(root, self.log, "demo", [], dry_run)
                self.assertEqual(error.exception.code, EXIT_REFUSED)
                self.assertIn(str(self.config), error.exception.message)
                self.assertIn("Register the project", error.exception.message)
                writer.assert_not_called()

    def test_non_project_uses_host_fallback_and_registered_project_is_selected(self):
        for key in ("docs/demo.md", "docs/projects/example/demo.md"):
            self.assertEqual(
                state.require_initialization_project(self.host / key, self.host),
                self.host,
            )
        self.config.write_text("{}\n")
        for root in (self.host, self.project):
            self.assertEqual(state.require_initialization_project(self.log, root), self.project)

    def test_misplaced_binding_is_reported_and_refuses_before_writer(self):
        old = self.run_file("old.json", "projects/demo/docs/demo.md")
        original = old.read_bytes()
        self.config.write_text("{}\n")
        for root in (self.host, self.project):
            doc = parse_text(self.log.read_bytes(), self.log, root)
            diagnostic, = run_diagnostics(doc)
            self.assertEqual(diagnostic["code"], "MISPLACED_RUN")
            for part in (str(old), str(self.project), "coordinating Agent"):
                self.assertIn(part, diagnostic["message"])
            for dry_run in (True, False):
                with (
                    self.subTest(root=root, dry_run=dry_run),
                    patch.object(unified, "initialization_writer") as writer,
                    self.assertRaisesRegex(LbError, "Misplaced Run"),
                ):
                    unified.initialize(root, self.log, "demo", [], dry_run)
                writer.assert_not_called()
        self.assertEqual(old.read_bytes(), original)
        self.assertFalse((self.project / "lb").exists())

    def test_host_run_with_same_name_and_companion_match_is_unrelated(self):
        self.config.write_text("{}\n")
        self.run_file("demo.json", "docs/demo.md", ("projects/demo/docs/demo.md",))
        for root in (self.host, self.project):
            self.assertEqual(unified.misplaced_runs(root, self.log), [])
            self.assertEqual(unified.guard_initialization(root, self.log), self.project)

    def test_project_entry_does_not_follow_host_state_directory_symlink(self):
        self.config.write_text("{}\n")
        old = self.run_file("old.json", "projects/demo/docs/demo.md")
        other = self.host / "other"
        old.parent.rename(other)
        old.parent.symlink_to(other, target_is_directory=True)
        self.assertEqual(unified.misplaced_runs(self.project, self.log), [])
