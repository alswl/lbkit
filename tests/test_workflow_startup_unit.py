"""Component checks for bounded skill resolution and startup evidence."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from logbook_cli.document import LbError, parse_text
from logbook_cli.render import json_output
from logbook_cli.services import skill_capabilities as skills
from logbook_cli.services import startup_prompt as startup
from logbook_cli.services import workflow_publication as publication
from logbook_cli.services import workflows


class ExecutionSkillTests(unittest.TestCase):
    def test_crlf_preserves_skill_status_version_and_raw_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            location = root / ".agents/skills/example/SKILL.md"
            location.parent.mkdir(parents=True)
            for physical in (False, True):
                for status in ("retired", "available", "invalid"):
                    with self.subTest(physical=physical, status=status):
                        raw = f"---\r\nstatus: {status}\r\nversion: 1.0.0\r\n---\r\n".encode()
                        location.write_bytes(raw)
                        if status == "invalid":
                            with self.assertRaisesRegex(
                                LbError, "invalid skill definition"
                            ):
                                skills.definition(
                                    str(root), "example", physical=physical
                                )
                        else:
                            info = skills.definition(
                                str(root), "example", physical=physical
                            )
                            self.assertEqual(info["status"], status)
                            self.assertEqual(info["version"], "1.0.0")
                            self.assertEqual(
                                info["definition_digest"],
                                hashlib.sha256(raw).hexdigest(),
                            )

    def test_scope_pins_owner_checkout_and_registered_worktree(self):
        root = Path("/example")
        text = (
            "# Example\n\nWorking directories:\n\n- local\n"
            "  - `/example/business/.worktrees/feature`\n"
            "  - `/example/other`\n\n"
            "## Stage 1\n\n- [ ] Review @business\n    - Skills: review\n"
        )
        doc = parse_text(text.encode(), root / "main.md", root)
        task = doc.stages[0].tasks[0]
        workdir = "/example/business/.worktrees/feature"
        context = {"repository_ref": "business", "working_directory": workdir}
        binding = {"machine": "local", "work_context": context}
        self.assertEqual(
            skills.approved_execution_directory(doc, task, binding),
            (workdir, "/example/business"),
        )
        for cwd, repo, pattern in (
            ("relative", "business", "not a registered"),
            ("/example/other", "business", "does not match"),
            (workdir, "other", "does not match"),
        ):
            with (
                self.subTest(cwd=cwd, repo=repo),
                self.assertRaisesRegex(LbError, pattern),
            ):
                skills.approved_execution_directory(
                    doc,
                    task,
                    {
                        "machine": "local",
                        "work_context": {
                            "repository_ref": repo,
                            "working_directory": cwd,
                        },
                    },
                )

    def test_probe_checks_git_common_path_and_refuses_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            base = root / "checkout"
            base.mkdir()
            common = base / ".git"
            common.mkdir()
            location = base / ".agents/skills/example/SKILL.md"
            location.parent.mkdir(parents=True)
            location.write_text("---\nstatus: available\n---\n")
            with patch.object(
                skills.subprocess,
                "run",
                return_value=CompletedProcess(
                    [],
                    0,
                    f"{base}\n{common}\n",
                ),
            ):
                self.assertEqual(
                    skills.execution_definitions(str(base), str(base), ["example"])[
                        "verified"
                    ][0]["status"],
                    "available",
                )
                with self.assertRaisesRegex(LbError, "approved Git repository"):
                    skills.execution_definitions(
                        str(base), str(root / "other"), ["example"]
                    )
                outside = root / "outside.md"
                outside.write_bytes(location.read_bytes())
                location.unlink()
                location.symlink_to(outside)
                with self.assertRaisesRegex(LbError, "readable regular file"):
                    skills.execution_definitions(str(base), str(base), ["example"])


class StartupEvidenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.main = self.root / "main.md"
        self.main.write_bytes(b"unchanged")
        self.store = self.root / "private"
        self.store.mkdir(mode=0o700)
        self.saved = self.store / "original.json"
        path = "workflows/example/docs/main.md"
        self.rendered = {
            "selection": {"chain": [{"path": path, "resolved": path}]},
            "provenance": {
                "workflow": path,
                "template_digest": "test",
                "inputs": {"rulings": {"SUBJECT": "示例"}},
            },
            "content_token": hashlib.sha256(self.main.read_bytes()).hexdigest(),
        }
        self.receipt = {
            "path": "main.md",
            "dry_run": False,
            "content": None,
            "provenance": self.rendered["provenance"],
            "initialization_required": True,
            "bindings": "pending",
            "managed_workflow_complete": False,
            "next": workflows.CREATION_NEXT,
        }
        self.saved.write_bytes(json_output(self.receipt).encode("utf-8"))
        self.saved.chmod(0o600)

    def proof(self, name="example"):
        return startup.prove_receipt(
            self.root, self.main, name, self.saved, self.store, self.rendered, True
        )

    def test_docs_only_receipt_preserves_actual_bytes_and_attributes_new_selection(
        self,
    ):
        _, _, selection = self.proof()
        self.assertEqual(selection["source"], "docs-only-continuation")
        self.assertEqual(selection["version"], 1)
        self.assertEqual(
            selection["original_receipt_sha256"],
            hashlib.sha256(self.saved.read_bytes()).hexdigest(),
        )
        self.assertNotIn("publication_identity", selection)
        with self.assertRaisesRegex(LbError, "canonical workflow name"):
            self.proof("alias")
        self.main.write_text("changed")
        with self.assertRaisesRegex(LbError, "unchanged main"):
            self.proof()

    def test_swapped_tampered_or_unprotected_receipt_refuses(self):
        for amendment in (
            {"path": "other.md"},
            {"selection": {}},
            {"dry_run": True},
            {"initialization_required": 1},
        ):
            with self.subTest(amendment=amendment), self.assertRaises(LbError):
                self.saved.write_bytes(
                    json_output(self.receipt | amendment).encode("utf-8")
                )
                self.proof()
        self.saved.write_bytes(json_output(self.receipt).encode("utf-8"))
        self.saved.chmod(0o644)
        with self.assertRaisesRegex(LbError, "private, singly linked"):
            self.proof()

    def test_docs_only_requires_exact_utf8_stdout(self):
        original = self.saved.read_bytes()
        self.assertIn("示例".encode(), original)
        self.proof()
        for changed in (
            original + b" ",
            original.removesuffix(b"\n"),
            json.dumps(self.receipt, ensure_ascii=True, indent=2).encode() + b"\n",
            json_output(dict(reversed(list(self.receipt.items())))).encode(),
        ):
            with (
                self.subTest(changed=changed),
                self.assertRaisesRegex(LbError, "stdout bytes"),
            ):
                self.saved.write_bytes(changed)
                self.proof()

    def test_managed_replay_keeps_receipt_checks_for_a_progressed_main(self):
        path = publication.receipt_path(self.root, self.main, self.store)
        receipt = self.receipt | {
            "selection": self.rendered["selection"] | {"main": "main.md"},
            "publication_identity": publication.file_identity(self.main.stat()),
            "content_token": self.rendered["content_token"],
        }
        path.write_text(json.dumps(receipt))
        self.main.write_text("normal progress")
        args = (self.root, self.main, "example", path, self.store, self.rendered, False)
        with self.assertRaisesRegex(LbError, "unchanged main"):
            startup.prove_receipt(*args)
        startup.prove_receipt(*args, managed_replay=True)
        path.write_text(json.dumps(receipt | {"path": "other.md"}))
        with self.assertRaisesRegex(LbError, "original successful creation receipt"):
            startup.prove_receipt(*args, managed_replay=True)

    def test_article_prompt_checks_front_matter(self):
        selector = "docs/article.md"
        self.assertEqual(
            startup.article_prompt("# Prompt\n", selector),
            '---\narticle: "docs/article.md"\n---\n\n# Prompt\n',
        )
        valid = "---\nmode: research\n---\n\n# Prompt\n"
        self.assertIn("mode: research", startup.article_prompt(valid, selector))
        for invalid in (
            "---\narticle: docs/other.md\n---\n",
            "---\nmode: unsupported\n---\n",
            "---\nyaml: [\n---\n",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(LbError):
                startup.article_prompt(invalid, selector)
