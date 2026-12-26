"""Component-level checks for pair identity and create-only attribution."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from logbook_cli.document import LbError
from logbook_cli.services import workflow_pairs as pairs
from logbook_cli.services import workflow_publication as publication

TEMPLATE = (
    Path(__file__).parents[1]
    / "skills/lb-scaffold/evals/fixtures/managed-scaffold/example.md"
).read_bytes()


class PairTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for name in ("base", "child", "alias"):
            directory = self.root / "workflows" / name
            (directory / "docs").mkdir(parents=True)
            (directory / "prompts").mkdir()
            (directory / "prompts/start.md").write_text(name)
        self.docs = self.root / "workflows/base/docs/main.md"
        self.docs.write_bytes(TEMPLATE)
        self.child = self.root / "workflows/child/docs/child.md"
        self.child.write_text("---\nparent: base\n---\n")
        (self.root / "workflows/alias/docs/link.md").symlink_to(self.child)

    def test_same_receipt_distinct_logical_selection(self):
        child = pairs.inspect(self.root, "child")
        alias = pairs.inspect(self.root, "alias")
        self.assertTrue(alias["contract_valid"])
        self.assertEqual(child["docs_token"], alias["docs_token"])
        self.assertNotEqual(child["version_token"], alias["version_token"])
        self.assertEqual(alias["prompt"], "alias")
        self.assertEqual(
            [row["name"] for row in alias["chain"]], ["alias", "child", "base"]
        )
        with self.assertRaises(LbError):
            pairs.guard_structural_write(self.root, self.docs)

    def test_skill_dependency_and_human_gate_share_task_parser(self):
        task = (
            "- [ ] Human review: confirm scope\n    <!-- lb-task a -->\n"
            "    - Skills: missing-skill\n    - Depends: b\n"
            "- [ ] Prepare\n    <!-- lb-task b -->\n    - Depends: a"
        )
        self.docs.write_bytes(TEMPLATE.replace(b"- [ ] Review example", task.encode()))
        result = pairs.inspect(self.root, "base")
        self.assertIsNone(result["version_token"])
        cycle = [f for f in result["findings"] if "cycle" in f.get("detail", "")]
        self.assertEqual(
            [f["task"] for f in cycle], ["Human review: confirm scope", "Prepare"]
        )
        self.assertLess(cycle[0]["body_line"], cycle[1]["body_line"])
        self.docs.write_bytes(
            self.docs.read_bytes().replace(b"Depends: a", b"Depends: absent")
        )
        missing = [
            f
            for f in pairs.inspect(self.root, "base")["findings"]
            if "unknown dependency" in f.get("detail", "")
        ]
        self.assertEqual(
            [(f["task"], f["body_line"]) for f in missing],
            [("Prepare", cycle[1]["body_line"])],
        )
        (skill,) = [f for f in result["findings"] if f["kind"] == "skill"]
        self.assertEqual(skill["name"], "missing-skill")
        self.assertEqual(skill["status"], "pending_verification")
        (gate,) = [f for f in result["findings"] if f["kind"] == "human_gate"]
        self.assertEqual(gate["status"], "pending")

    def test_only_unresolved_skill_references_are_deferred(self):
        task = b"- [ ] Review example @example\n    - Skills: example-skill"
        self.docs.write_bytes(TEMPLATE.replace(b"- [ ] Review example", task))
        result = pairs.inspect(self.root, "base")
        self.assertTrue(result["contract_valid"])
        self.assertIsNotNone(result["version_token"])
        definition = self.root / ".agents/skills/example-skill/SKILL.md"
        definition.parent.mkdir(parents=True)
        definition.write_text("---\nstatus: retired\n---\n")
        self.assertFalse(pairs.inspect(self.root, "base")["contract_valid"])
        definition.write_text("---\nstatus: available\n---\n")
        self.assertTrue(pairs.inspect(self.root, "base")["contract_valid"])
        self.docs.write_bytes(TEMPLATE.replace(b"- [ ] Review example", task + b" ->"))
        self.assertFalse(pairs.inspect(self.root, "base")["contract_valid"])

    def test_pair_render_keeps_task_identity_for_first_send(self):
        task = b"- [ ] Review example @example\n    <!-- lb-task review -->\n    - Skills: external"
        self.docs.write_bytes(TEMPLATE.replace(b"- [ ] Review example", task))
        result = pairs.inspect(self.root, "base")
        inputs = self.root / "inputs.json"
        inputs.write_text(json.dumps({
            "date": "2026-01-01", "working_directories": "- local\n  - `/example`",
            "rulings": {"SUBJECT": "Review"},
        }))
        rendered = pairs.render(str(self.root), "base", str(inputs), result["version_token"])
        self.assertIn(task.decode(), rendered.value["content"])

    def test_human_gate_bypass_requires_reason_without_changing_task_state(self):
        tasks = (
            "- [ ] Human review: ordinary gate\n"
            "- [ ] Human review: independent work\n"
            "    - 状态：🔀 可越过：later tasks read different files\n"
            "- [-] Human review: withdrawn\n"
            "    - Resolution: human-cancelled: owner decision — withdrawn [task-sha256:94bcbb0ca476083157611cfaea773918ecf993fbfc8fbd57e68920340b349080]\n"
            "- [ ] Human review: missing reason\n"
            "    - 状态：🔀 可越过：  "
        )
        self.docs.write_bytes(TEMPLATE.replace(b"- [ ] Review example", tasks.encode()))
        result = pairs.inspect(self.root, "base")
        gates = [f for f in result["findings"] if f["kind"] == "human_gate"]
        self.assertEqual(
            [f["status"] for f in gates], ["pending", "pending", "skipped", "invalid"]
        )
        self.assertEqual(gates[-1]["annotation_line"], gates[-1]["body_line"] + 1)
        self.assertIn("reason", gates[-1]["detail"])
        self.assertEqual(len(result["issues"]), 1)
        self.assertFalse(result["contract_valid"])
        self.assertIsNone(result["version_token"])

    def test_initialization_rejects_shared_main_and_companion(self):
        from logbook_cli import unified

        ordinary = self.root / "ordinary.md"
        ordinary.write_bytes(TEMPLATE)
        for main, companions in [(self.docs, []), (ordinary, [str(self.docs)])]:
            with self.subTest(main=main), self.assertRaisesRegex(LbError, "shared"):
                unified.initialize(self.root, main, "sample", companions)
            self.assertFalse((self.root / "lb").exists())

    def test_invalid_parent_and_duplicate_prompt(self):
        for name in ("child", "missing", "../outside"):
            self.child.write_text(f"---\nparent: {name}\n---\n")
            self.assertIsNone(pairs.inspect(self.root, "child")["version_token"])
        (self.root / "workflows/base/prompts/second.md").touch()
        self.assertEqual(len(pairs.inspect(self.root, "base")["prompt_candidates"]), 2)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.store = self.root / "recovery"
        self.store.mkdir(mode=0o700)
        self.target = self.root / "result.md"
        self.receipt = {"operation": "sample"}

    def publish(self):
        return publication.publish(
            self.root, self.target, b"candidate", self.store, "reviewed", self.receipt
        )

    def test_foreign_identical_bytes_do_not_establish_origin(self):
        self.target.write_bytes(b"candidate")
        with self.assertRaisesRegex(LbError, "competing creation"):
            self.publish()
        self.assertFalse(
            publication.receipt_path(self.root, self.target, self.store).exists()
        )

    def test_recover_link_before_receipt_and_preserve_later_edit(self):
        from unittest.mock import patch

        original = publication._private_link

        def interrupt(base, store, fd, name, data, manifest):
            if name.endswith(".json"):
                raise OSError("lost acknowledgement")
            return original(base, store, fd, name, data, manifest)

        with (
            patch.object(publication, "_private_link", interrupt),
            self.assertRaises(OSError),
        ):
            self.publish()
        inode = self.target.stat().st_ino
        self.assertEqual(self.publish()["operation"], self.receipt["operation"])
        self.assertEqual(self.target.stat().st_ino, inode)
        self.assertFalse(list(self.store.glob("*.stage")))
        self.target.write_bytes(b"human")
        with self.assertRaises(LbError):
            self.publish()
        self.assertEqual(self.target.read_bytes(), b"human")

    def test_replay_reclaims_only_this_publications_private_links(self):
        from unittest.mock import patch

        link = os.link
        for suffix in (".stage", ".json"):
            for after in (False, True):
                with self.subTest(suffix=suffix, after=after):
                    self.target = self.root / f"sample-{suffix}-{after}.md"
                    self.store = self.root / f"store-{suffix}-{after}"
                    self.store.mkdir(mode=0o700)
                    foreign = self.store / ".lb-unrelated"
                    foreign.write_bytes(b"human")

                    def interrupt(source, destination, **kwargs):
                        if not destination.endswith(suffix):
                            return link(source, destination, **kwargs)
                        if after:
                            link(source, destination, **kwargs)
                        raise OSError("interrupted")

                    with (
                        patch.object(os, "link", interrupt),
                        self.assertRaises(OSError),
                    ):
                        self.publish()
                    receipt = self.publish()
                    self.assertEqual(self.publish(), receipt)
                    self.assertEqual(foreign.read_bytes(), b"human")
                    self.assertCountEqual(
                        [p.suffix for p in self.store.iterdir() if p != foreign],
                        [".intent", ".json"],
                    )
                    self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)

    def test_recovery_preserves_edited_or_substituted_scratch(self):
        from unittest.mock import patch

        link = os.link

        def interrupt(source, destination, **kwargs):
            if destination.endswith(".stage"):
                raise OSError("interrupted")
            return link(source, destination, **kwargs)

        with patch.object(os, "link", interrupt), self.assertRaises(OSError):
            self.publish()
        (scratch,) = self.store.glob(".lb-*")
        scratch.write_bytes(b"human")
        with self.assertRaises(LbError):
            self.publish()
        self.assertEqual(scratch.read_bytes(), b"human")
        scratch.unlink()
        scratch.write_bytes(b"candidate")
        with self.assertRaises(LbError):
            self.publish()
        self.assertEqual(scratch.read_bytes(), b"candidate")
        self.assertFalse(self.target.exists())

    def test_public_recovery_directory_refused(self):
        os.chmod(self.store, 0o755)
        with self.assertRaisesRegex(LbError, "owner-private"):
            publication.private_store(self.root, self.store)
