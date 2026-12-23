"""Instance publication is a single-document operation, not sidecar creation."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from logbook_cli.document import EXIT_REFUSED, LbError, parse_text
from logbook_cli.services import workflows
from logbook_cli.services.common import Result
from logbook_cli.services.instance_status import binding_status, next_steps


class InstancePublicationTests(unittest.TestCase):
    def test_instance_returns_provenance_without_creating_old_state(self):
        content = "# Run\n\n## Stage 01 Build\n- [ ] Build feature\n"
        provenance = {
            "workflow": "workflows/example/docs/example.md",
            "template_digest": "digest",
            "inputs": {},
        }
        with (
            patch.object(workflows, "template"),
            patch.object(workflows, "lifecycle", return_value="ready"),
            patch.object(
                workflows,
                "render",
                return_value=Result(
                    {
                        "content": content,
                        "provenance": provenance,
                        "next": "bind companions",
                    }
                ),
            ),
            patch.object(workflows, "root_path", return_value=Path("/repo")),
            patch.object(Path, "is_symlink", return_value=False),
            patch.object(Path, "is_dir", return_value=True),
            patch.object(Path, "exists", return_value=False),
            patch.object(Path, "resolve", lambda path: path),
            patch.object(workflows, "check", return_value=[]),
            patch("logbook_cli.storage.create_bytes") as create,
            patch.object(workflows, "write_bytes") as old_writer,
        ):
            result = workflows.instantiate(
                "/repo", "example", "input.json", "token", "docs/run.md", False
            )
        create.assert_called_once_with(
            Path("/repo/docs/run.md"), content.encode(), False
        )
        old_writer.assert_not_called()
        self.assertEqual(result.value["provenance"], provenance)
        self.assertTrue(result.value["initialization_required"])
        self.assertNotIn("state_path", result.value)


class WorkflowDiffTests(unittest.TestCase):
    root = Path("/repo")
    thinking = "thinking/run.md"
    provenance = {
        "workflow": "workflows/example/docs/example.md",
        "template_digest": "a" * 64,
        "inputs": {
            "date": "2026-01-01",
            "working_directories": "- local\n  - `/approved/example`",
            "rulings": {"SUBJECT": "Example"},
        },
    }

    def document(self, body, *, bound=True):
        doc = parse_text(body.encode(), self.root / self.thinking, self.root)
        if bound:
            doc.markdown_authority = True
            doc.unified_state_path = self.root / "lb/run.json"
        return doc

    def section(self, payload=None):
        if payload is None:
            payload = json.dumps(self.provenance)
        return f"## Workflow creation receipt\n\n```json\n{payload}\n```\n"

    def test_reads_only_selected_bound_record_and_reports_drift(self):
        body = "Notes\n\n" + self.section() + "\n  ## Follow-up\n\nNotes\n"
        doc = self.document(body.replace("\n", "\r\n"))
        current = parse_text(b"# Template\n", self.root / self.provenance["workflow"], self.root)
        with (
            patch.object(workflows, "load", return_value=doc) as load,
            patch.object(workflows, "template", return_value=current) as template,
        ):
            result = workflows.difference(str(self.root), self.thinking)
        self.assertEqual(result.value, {
            "pinned": self.provenance,
            "current_digest": current.token,
            "changed": True,
            "instance_modified": False,
        })
        load.assert_called_once_with(str(self.root), self.thinking)
        template.assert_called_once_with(str(self.root), "example")
        self.assertEqual(doc.text, body.replace("\n", "\r\n"))

    def test_keeps_legacy_workflow_record(self):
        doc = self.document("# Legacy\n", bound=False)
        current = self.document("# Template\n", bound=False)
        legacy = {**self.provenance, "workflow": "notes.md", "template_digest": current.token, "id": "original"}
        doc.metadata = {"workflow": {"original": legacy}}
        with patch.object(workflows, "load", side_effect=[doc, current]) as load:
            result = workflows.difference(str(self.root), self.thinking)
        self.assertEqual(load.call_args.args, (str(self.root), "notes.md"))
        self.assertEqual(result.value["pinned"], legacy)
        self.assertFalse(result.value["changed"])

    def test_refuses_references_hidden_examples_and_unbound_blocks(self):
        reference = "# Thinking\n\nSee [template](../workflows/example/docs/example.md).\n"
        for body, bound in (
            (reference, True),
            (reference + "\n````md\n" + self.section() + "````\n", True),
            (reference + "\n<!--\n" + self.section() + "-->\n", True),
            (reference + "\n" + self.section(), False),
            (reference + "\n" + self.section() * 2, True),
        ):
            with self.subTest(body=body, bound=bound):
                doc = self.document(body, bound=bound)
                with patch.object(workflows, "load", return_value=doc) as load:
                    with self.assertRaisesRegex(LbError, "one pinned workflow record") as error:
                        workflows.difference(str(self.root), self.thinking)
                self.assertEqual(error.exception.code, EXIT_REFUSED)
                load.assert_called_once()

    def test_refuses_malformed_receipt_before_loading_template(self):
        for payload in (
            '{"workflow":"first","workflow":"second"}',
            json.dumps({**self.provenance, "workflow": "../outside.md"}),
            json.dumps({**self.provenance, "workflow": "notes.md"}),
            json.dumps({**self.provenance, "workflow": "workflows/example/docs/archive/example.md"}),
            json.dumps({**self.provenance, "template_digest": "not-a-token"}),
            json.dumps({**self.provenance, "inputs": {}}),
        ):
            with self.subTest(payload=payload):
                doc = self.document(self.section(payload))
                with patch.object(workflows, "load", return_value=doc) as load:
                    with self.assertRaisesRegex(LbError, "invalid workflow creation receipt") as error:
                        workflows.difference(str(self.root), self.thinking)
                self.assertEqual(error.exception.code, EXIT_REFUSED)
                load.assert_called_once()

    def test_refuses_path_to_another_document_in_workflow_docs(self):
        payload = json.dumps({**self.provenance, "workflow": "workflows/example/docs/notes.md"})
        doc = self.document(self.section(payload))
        current = parse_text(b"# Template\n", self.root / self.provenance["workflow"], self.root)
        with (
            patch.object(workflows, "load", return_value=doc),
            patch.object(workflows, "template", return_value=current),
            self.assertRaisesRegex(LbError, "pinned path does not identify") as error,
        ):
            workflows.difference(str(self.root), self.thinking)
        self.assertEqual(error.exception.code, EXIT_REFUSED)

    def test_refuses_indented_duplicate_receipt_headings(self):
        for indent in (" ", "  ", "   "):
            with self.subTest(indent=indent):
                doc = self.document(self.section() + "\n" + indent + self.section())
                with self.assertRaisesRegex(LbError, "one pinned workflow record") as error:
                    workflows.read_creation_provenance(doc)
                self.assertEqual(error.exception.code, EXIT_REFUSED)


class InstanceTests(unittest.TestCase):
    def test_missing_receipt(self):
        self.assertEqual(
            next_steps(True, "missing", "pending", "missing", "missing", [], False),
            ["verify_original_receipt"],
        )

    def test_conflicting_paths(self):
        run = {"identity": {"log_path": "main", "document_paths": ["main", "other"]}}
        self.assertEqual(
            binding_status(run, "main", ["main", "prompt", "thinking"]), "conflict"
        )

    def test_preserve_prompt(self):
        self.assertEqual(
            next_steps(True, "verified", "pending", "edited", "missing", [], False),
            ["review_prompt", "prepare_thinking"],
        )

    def test_only_missing(self):
        self.assertEqual(
            next_steps(True, "verified", "complete", "matched", "verified", [], False),
            ["sync_state"],
        )
        self.assertFalse(
            next_steps(True, "verified", "complete", "matched", "verified", [], True)
        )
