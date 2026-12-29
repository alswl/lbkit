import ast
import unittest
from importlib.util import resolve_name
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from logbook_cli import query_contract, unified, views
from logbook_cli.document import LbError, parse_text
from logbook_cli.models import Field, TaskAnnotation
from logbook_cli.services.common import QuerySnapshot, query_snapshot, query_step

BODY = b"# Example\n\n## Stage 01 Delivery\n\n- [/] Inspect @example\n  <!-- lb-task T1 -->\n"


def imports_commands(tree, package):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = resolve_name("." * node.level + module, package)
            targets = [module] + [f"{module}.{alias.name}" for alias in node.names]
        else:
            continue
        if any(
            target == "logbook_cli.commands"
            or target.startswith("logbook_cli.commands.")
            for target in targets
        ):
            yield node.lineno


class QueryLayerTests(unittest.TestCase):
    def test_services_do_not_import_commands(self):
        package_root = Path(query_contract.__file__).parent
        violations = []
        for path in sorted((package_root / "services").rglob("*.py")):
            relative = path.relative_to(package_root)
            package = ".".join(("logbook_cli", *relative.parts[:-1]))
            lines = imports_commands(ast.parse(path.read_bytes()), package)
            violations.extend(f"{relative}:{line}" for line in lines)
        self.assertEqual(violations, [])

    def test_import_check_includes_relative_and_local_imports(self):
        tree = ast.parse(
            "from .. import commands\n"
            "def load():\n"
            "    from ..commands import common\n"
            "    import logbook_cli.commands.common\n"
            "    from .common import Result\n"
        )
        self.assertEqual(list(imports_commands(tree, "logbook_cli.services")), [1, 3, 4])


def document(data=BODY):
    root = Path("/example")
    doc = parse_text(data, root / "docs/test.md", root)
    doc.markdown_authority = True
    doc.metadata = {"document": {"identity": {"uuid": "run"}}}
    doc.sync_status = "synced"
    return doc


class QueryViewTests(unittest.TestCase):
    def test_position_and_effective_state_follow_body_not_projection(self):
        doc = document(b"\n" + BODY)
        doc.sync_status = "stale"
        doc.stages[0].tasks[0].annotations.append(
            TaskAnnotation(Field.BLOCKER, "wait", 7, "")
        )
        (row,) = views.query_tasks(doc)
        self.assertEqual(
            row["locator"], {"path": "docs/test.md", "line": 6, "kind": "current"}
        )
        self.assertEqual((row["id"], row["status"]), ("T1", "blocked"))
        self.assertEqual(
            views.query_tasks(doc, preview=True)[0]["locator"]["kind"], "preview"
        )
        self.assertEqual(
            [s["freshness"] for s in views.query_sources(doc)], ["current", "stale"]
        )
        doc.sync_status = "missing"
        self.assertEqual(views.query_sources(doc)[1]["freshness"], "unknown")

    def test_missing_and_duplicate_identity_keep_only_document_facts(self):
        doc = document(BODY + b"- [!] Wait @example\n")
        self.assertEqual(views.query_tasks(doc)[1]["identity_gap"], "missing_identity")
        doc = document(BODY + b"- [/] Wait @example\n  <!-- lb-task T1 -->\n")
        rows = views.query_tasks(doc)
        self.assertEqual(len(rows), 2)
        self.assertTrue(
            all(
                r["id"] is None and r["identity_gap"] == "duplicate_identity"
                for r in rows
            )
        )
        with self.assertRaises(LbError):
            views.task_rows(doc)

    def test_scope_and_version_domains(self):
        doc = document()
        self.assertEqual(query_contract.query_scope(doc, task_id="T1")["run_id"], "run")
        rules = query_contract.write_requirements(doc)
        self.assertFalse(rules["document"]["expect_version"])
        self.assertTrue(rules["document"]["sync_required"])
        self.assertEqual(rules["execution"]["source"], "execution.version_token")
        self.assertEqual(rules["monitoring"]["source"], "version_token")
        self.assertEqual(rules["monitoring"]["context"], "agent monitoring context")
        doc.markdown_authority = False
        self.assertIsNone(query_contract.query_scope(doc)["run_id"])
        rules = query_contract.write_requirements(doc)
        self.assertTrue(rules["document"]["expect_version"])
        self.assertEqual(rules["document"]["source"], "version_token")
        self.assertFalse(rules["document"]["sync_required"])
        self.assertEqual(rules["execution"]["source"], "execution.version_token")
        self.assertEqual(rules["monitoring"]["source"], "version_token")
        self.assertEqual(rules["monitoring"]["context"], "agent observation context")

    def test_blocked_read_and_redacted_failure(self):
        gap = query_contract.query_gap("unknown_delivery", "op", retry_safe=True)
        self.assertFalse(gap["retry_safe"])
        result = query_contract.query_result(
            scope={}, decision="blocked", sources=[], gaps=[gap], text="blocked"
        )
        self.assertEqual(result.code, 0)
        self.assertEqual(result.text, "blocked\n")
        self.assertEqual(result.value["gaps"], [gap])
        for code in (1, 2, 3, 4, 5):
            failure = query_contract.query_error(
                LbError("private", code), unknown_delivery=True
            )
            self.assertEqual(failure.code, code)
            self.assertNotIn("private", str(failure))
            self.assertFalse(failure.value["gaps"][0]["retry_safe"])


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.path = self.root / "test.md"
        self.path.write_bytes(BODY)
        self.doc = document()
        self.doc.root = self.root
        self.doc.path = self.path
        self.doc.unified_state_path = self.root / "run.json"
        self.run = {
            "identity": {"log_path": "test.md", "run_id": "run"},
            "execution": {"operations": {}, "tasks": {}, "facts": []},
        }
        self.locate = self.enterContext(
            patch(
                "logbook_cli.unified.locate",
                return_value=(self.doc.unified_state_path, self.run),
            )
        )
        self.enterContext(
            patch("logbook_cli.repository.read_document", return_value=self.doc)
        )

    def read(self, **options):
        return query_snapshot(str(self.root), "test.md", **options)

    def test_default_is_local_and_does_not_project_optional_sections(self):
        with (
            patch("logbook_cli.observation.read") as monitoring,
            patch("logbook_cli.execution.read") as execution,
        ):
            snapshot = self.read()
            monitoring.assert_not_called()
            execution.assert_not_called()
        self.assertIsNone(snapshot.execution)
        self.assertIsNone(snapshot.monitoring)
        self.assertEqual(list(self.root.iterdir()), [self.path])
        with self.assertRaises(ValueError):
            snapshot.execution_rows([])

    def test_rejects_escape_and_companion(self):
        with TemporaryDirectory() as outside:
            target = Path(outside) / "other.md"
            target.write_bytes(BODY)
            (self.root / "alias").symlink_to(target)
            with self.assertRaises(LbError):
                query_snapshot(str(self.root), "alias")
        self.locate.assert_not_called()
        self.run["identity"]["log_path"] = "other.md"
        with self.assertRaises(LbError):
            self.read()

    def test_unclaimed_and_distinct_tokens(self):
        with patch("logbook_cli.observation.read", return_value=(None, "monitor")):
            snapshot = self.read(with_execution=True, with_monitoring=True)
        self.assertEqual(
            snapshot.execution_version, unified.section_token(self.run, "execution")
        )
        self.assertEqual(snapshot.monitoring_version, "monitor")
        (row,) = snapshot.execution_rows(views.query_tasks(self.doc))
        self.assertEqual(row["run_coordinator"]["status"], "unclaimed")
        self.assertEqual(row["status"], "unassigned")

    def test_authority_change_has_distinct_diagnostic(self):
        self.doc.metadata["document"]["identity"]["uuid"] = "other"
        with self.assertRaises(LbError) as caught:
            self.read()
        failure = query_contract.query_error(caught.exception)
        self.assertEqual(failure.value["error"], "inconsistent_snapshot")
        self.assertEqual(failure.code, 4)

    def test_mixed_revisions_fail_closed(self):
        with patch(
            "logbook_cli.observation.read", side_effect=[(None, "a"), (None, "b")]
        ):
            with self.assertRaisesRegex(LbError, "inconsistent"):
                self.read(with_monitoring=True)
        self.locate.side_effect = [
            self.locate.return_value,
            (self.doc.unified_state_path, self.run | {"execution": {}}),
        ]
        with self.assertRaisesRegex(LbError, "inconsistent"):
            self.read(with_execution=True)
        self.locate.side_effect = None
        self.path.write_bytes(BODY + b"\n")
        with self.assertRaisesRegex(LbError, "inconsistent"):
            self.read()

    def test_legacy_does_not_invent_run_ownership(self):
        self.locate.return_value = (None, None)
        self.doc.markdown_authority = False
        self.doc.unified_state_path = None
        with (
            patch("logbook_cli.services.common.parse", return_value=self.doc),
            patch("logbook_cli.execution.read", return_value=(None, b"", None)),
            patch("logbook_cli.state.load", return_value=(None, {})),
        ):
            snapshot = self.read(with_execution=True)
        (row,) = snapshot.execution_rows([{"id": "T1", "human": False}])
        self.assertIsNone(row["run_coordinator"])
        self.assertEqual(row["status"], "unverified")


class StepTests(unittest.TestCase):
    def test_only_current_original_operation_can_prove_delivery(self):
        binding = {"id": "b", "session_id": "s", "subject": {"subject_id": "worker"}}
        request = {
            "run_id": "run",
            "task_id": "T1",
            "binding_id": "b",
            "session_id": "s",
            "binding_digest": unified.digest(binding),
            "recipient": "worker",
        }
        op = {
            "id": "op",
            "request": request,
            "outcome": "submitted",
            "provenance": "adapter",
        }
        snapshot = QuerySnapshot(
            document(),
            {
                "operations": {"op": op},
                "tasks": {
                    "T1": {
                        "current_binding_id": "b",
                        "execution_bindings": {"b": binding},
                    }
                },
            },
            "version",
        )
        self.assertEqual(
            query_step("check", required_context="document", satisfied=True)["state"],
            "unknown",
        )
        self.assertEqual(snapshot.delivery_step("T1", "other")["state"], "unknown")
        for key in request:
            op["request"] = request | {key: "old"}
            self.assertEqual(
                snapshot.delivery_step("T1", "op")["state"], "unknown", key
            )
        op["request"] = request | {"action": "self-check"}
        self.assertEqual(snapshot.delivery_step("T1", "op")["state"], "unknown")
        op["request"] = request
        for outcome, expected in [
            ("submitted", "satisfied"),
            ("not_submitted", "pending"),
            ("unknown", "blocked"),
        ]:
            op["outcome"] = outcome
            self.assertEqual(snapshot.delivery_step("T1", "op")["state"], expected)
        snapshot.doc.sync_status = "stale"
        self.assertEqual(
            snapshot.delivery_step("T1", "op")["blocked_by"], ["unknown_delivery"]
        )
        op["outcome"] = "submitted"
        self.assertEqual(snapshot.delivery_step("T1", "op")["state"], "unknown")
