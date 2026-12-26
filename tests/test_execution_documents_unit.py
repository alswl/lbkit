"""Unit coverage for role selection and retained execution queries."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logbook_cli import legacy_conversion, unified
from logbook_cli.document import EXIT_REFUSED, LbError, parse_text
from logbook_cli.repository import event_context
from logbook_cli.services import dispatches, skill_capabilities


class ExecutionDocumentsTest(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.log_key = "docs/work.md"
        self.thinking_key = "thinking/work.md"
        self.prompt_key = "prompts/work.md"
        self.log_doc = self.document(self.log_key)
        self.thinking_doc = self.document(self.thinking_key)
        self.document(self.prompt_key)
        self.run_id = "a" * 32
        self.log_doc.metadata["document"] = {"identity": {"uuid": self.run_id}}
        self.run = {
            "identity": {
                "run_id": self.run_id,
                "log_path": self.log_key,
                "document_paths": [self.log_key, self.prompt_key, self.thinking_key],
            },
            "execution": {"facts": [], "operations": {}},
        }
        self.thinking_doc.run_event_context = event_context(self.run, self.thinking_key)
        self.run_path = self.root / "lb" / "work.json"
        self.enterContext(
            patch.object(unified, "locate", return_value=(self.run_path, self.run))
        )
        self.enterContext(
            patch.object(
                dispatches,
                "load",
                side_effect=lambda root, name: (
                    self.log_doc if name == self.log_key else self.thinking_doc
                ),
            )
        )

    def document(self, key):
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        doc = parse_text(b"# Work\n", path, self.root)
        doc.markdown_authority = True
        return doc

    def test_retained_queries_preserve_tasks_and_owners_in_either_order(self):
        dispatches_by_id = {
            f"dispatch-{key}": {
                "id": f"dispatch-{key}",
                "task_id": f"task-{key}",
                "owner": f"worker-{key}",
                "log_id": self.run_id,
                "status": "prepared",
            }
            for key in ("one", "two")
        }
        usage = {"id": "usage-one", "task_id": "task-one", "log": self.log_key}
        self.thinking_doc.legacy_history = {
            "dispatch": dispatches_by_id,
            "skill-usage": {"usage-one": usage},
        }
        for path in (self.thinking_key, str(self.thinking_doc.path)):
            with self.subTest(path=path):
                self.run["identity"]["document_paths"].reverse()
                self.assertEqual(
                    dispatches.show(self.root, self.log_key, path).value["dispatches"],
                    list(dispatches_by_id.values()),
                )
                self.assertEqual(
                    skill_capabilities.usage(self.root, self.log_key, path).value[
                        "usage"
                    ],
                    [usage],
                )
        self.assertEqual(dispatches.read(self.log_doc, self.thinking_doc), [])

    def test_refuses_prompt_and_missing_role_but_allows_true_empty(self):
        for query, field in (
            (dispatches.show, "dispatches"),
            (skill_capabilities.usage, "usage"),
        ):
            with self.subTest(field=field):
                self.run["identity"]["document_paths"] = [
                    self.log_key,
                    self.prompt_key,
                    self.thinking_key,
                ]
                self.assertEqual(
                    query(self.root, self.log_key, self.thinking_key).value[field], []
                )
                with self.assertRaisesRegex(LbError, "Thinking differs") as refused:
                    query(self.root, self.log_key, self.prompt_key)
                self.assertEqual(refused.exception.code, EXIT_REFUSED)
                self.run["identity"]["document_paths"].remove(self.thinking_key)
                with self.assertRaisesRegex(LbError, "missing Thinking role"):
                    query(self.root, self.log_key, self.prompt_key)

    def test_untyped_attachment_cannot_establish_thinking_role(self):
        prompt = "inputs/prompt.md"
        notes = "notes/thinking.md"
        self.thinking_doc = self.document(prompt)
        self.document(notes)
        for companions in ([prompt], [prompt, notes], [notes, prompt], [notes]):
            self.run["identity"]["document_paths"] = [self.log_key, *companions]
            for query in (dispatches.show, skill_capabilities.usage):
                for path in companions:
                    with self.subTest(
                        query=query.__name__, companions=companions, path=path
                    ):
                        with self.assertRaisesRegex(
                            LbError, "missing Thinking role"
                        ) as refused:
                            query(self.root, self.log_key, path)
                        self.assertEqual(refused.exception.code, EXIT_REFUSED)

    def test_verified_migration_binding_precedes_layout(self):
        notes = "decisions.md"
        self.thinking_doc = self.document(notes)
        self.thinking_doc.run_event_context = event_context(self.run, notes)
        self.run["identity"]["document_paths"].append(notes)
        source = self.run_path.with_name("original.json")
        source.parent.mkdir()
        payload = unified.encode(
            {
                "log": self.log_key,
                "thinking": notes,
                "facts": [],
                "operations": [],
            }
        )
        source.write_bytes(payload)
        self.run["legacy_migration"] = {
            "execution_name": "original",
            "sources": {"lb/original.json": legacy_conversion.checksum(payload)},
            "send_task_mapping": {},
        }
        for query, field in (
            (dispatches.show, "dispatches"),
            (skill_capabilities.usage, "usage"),
        ):
            self.assertEqual(query(self.root, self.log_key, notes).value[field], [])
            with self.assertRaisesRegex(LbError, "Thinking differs"):
                query(self.root, self.log_key, self.thinking_key)
