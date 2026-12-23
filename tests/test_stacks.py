"""Unit tests for Stacks source parsing, identity and query policy."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from logbook_cli.services import stacks

CARD = """---
id: pine
title: Pine
summary: Delivers events.
aliases: [wood relay]
provider: pine-labs
tags: [events, local]
related: []
adoption: {adopted: true, lightweight: true, event_driven: true}
resources:
  - {kind: docs, label: Handbook, target: "https://docs.example.org/relay"}
uses:
  - {log_id: meadow, status: verified, evidence: Receipt accepted.}
---
# Pine
"""


class SourceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "stacks/cards").mkdir(parents=True)
        (self.root / "projects").mkdir()
        self.write("projects/meadow.md", "# Meadow")
        self.write("stacks/catalog.yaml", "schema_version: 1\nlogs: {meadow: projects/meadow.md}")
        self.write("stacks/cards/pine.md", CARD)
        fd = os.open(self.root, stacks.DIR_FLAGS)
        self.addCleanup(os.close, fd)
        self.fd = fd

    def write(self, path, content):
        (self.root / path).write_text(content, encoding="utf-8")

    def load(self):
        return stacks.load(stacks.Snapshot(self.fd))

    def assert_invalid(self, code):
        with self.assertRaises(stacks.StackError) as raised:
            self.load()
        self.assertEqual(raised.exception.diagnostic.code, code)

    def test_duplicate_yaml_keys_and_explicit_yaml_extensions(self):
        samples = (
            "schema_version: 1\nlogs: {}\nlogs: {}",
            "schema_version: 1\nlogs: &logs {}",
            "schema_version: !!int 1\nlogs: {}",
            "schema_version: 1\nlogs: {<<: {}}",
            "%YAML 1.1\n---\nschema_version: 1\nlogs: {}",
        )
        for sample in samples:
            with self.subTest(sample=sample):
                self.write("stacks/catalog.yaml", sample)
                self.assert_invalid("SCHEMA_INVALID")

    def test_unpaired_unicode_in_a_path_is_invalid(self):
        self.write("stacks/catalog.yaml",
                   'schema_version: 1\nlogs: {meadow: "projects/\\uD800.md"}')
        self.assert_invalid("PATH_UNSAFE")

    def test_same_log_cannot_be_registered_twice_by_inode(self):
        os.link(self.root / "projects/meadow.md", self.root / "projects/harbor.md")
        self.write("stacks/catalog.yaml",
                   "schema_version: 1\nlogs: {meadow: projects/meadow.md, harbor: projects/harbor.md}")
        self.assert_invalid("IDENTITY_DUPLICATE")

    def test_duplicate_uses_and_unregistered_log(self):
        use = "  - {log_id: meadow, status: trial, evidence: Still in progress.}\n"
        self.write("stacks/cards/pine.md", CARD.replace("---\n# Pine", use + "---\n# Pine"))
        self.assert_invalid("IDENTITY_DUPLICATE")
        self.write("stacks/cards/pine.md", CARD.replace("log_id: meadow", "log_id: harbor"))
        self.assert_invalid("REFERENCE_INVALID")

    def test_portable_card_order_and_alias_collision(self):
        other = CARD.replace("id: pine", "id: pine-tools").replace("wood relay", "timber")
        self.write("stacks/cards/pine-tools.md", other)
        self.assertEqual([card["id"] for card in self.load().cards], ["pine", "pine-tools"])
        self.write("stacks/cards/pine-tools.md", other.replace("timber", "ＷＯＯＤ relay"))
        self.assert_invalid("IDENTITY_DUPLICATE")

    def test_reference_links_and_fence_exclusion(self):
        body = "\n```md\n[ignored](missing.md)\n```\n\n[log][meadow]\n\n"
        self.write("stacks/cards/pine.md", CARD + body + "[meadow]: ../../projects/meadow.md\n")
        self.load()
        self.write("stacks/cards/pine.md", CARD + body + "[meadow]: ../../projects/missing.md\n")
        self.assert_invalid("REFERENCE_INVALID")

    def test_parent_segment_does_not_hide_symlink_traversal(self):
        (self.root / "stacks/cards/link").symlink_to(self.root / "projects")
        snapshot = stacks.Snapshot(self.fd)
        with self.assertRaises(stacks.StackError) as raised:
            stacks.link_target(snapshot, "link/../pine.md", "stacks/cards/pine.md", 1)
        self.assertEqual(raised.exception.diagnostic.code, "PATH_UNSAFE")

    def test_body_resources_coalesce_and_preserve_original_projection(self):
        self.write("stacks/cards/pine.md", CARD + """
<!-- lb-stack:resources -->

- docs: [Handbook][handbook]
- docs: [Runbook](http://docs.example.org/runbook)
- docs: [Runbook](http://docs.example.org/runbook)
- skill: Review — `example/review`
- cli: Import — `cedar ingest`

[handbook]: https://DOCS.example.org/relay

[Ordinary link](https://docs.example.org/other)
""")
        resources = self.load().cards[0]["resources"]
        self.assertEqual([row["target"] for row in resources], [
            "https://docs.example.org/relay", "http://docs.example.org/runbook",
            "example/review", "cedar ingest",
        ])

    def test_body_resource_conflict_reports_both_declaration_lines(self):
        body = CARD + "\n<!-- lb-stack:resources -->\n\n- repo: [Source](https://docs.example.org/relay)\n"
        self.write("stacks/cards/pine.md", body)
        with self.assertRaises(stacks.StackError) as raised:
            self.load()
        diagnostics = raised.exception.diagnostics
        self.assertEqual([item.code for item in diagnostics], ["IDENTITY_DUPLICATE"] * 2)
        self.assertEqual([item.line for item in diagnostics], [
            len(body.splitlines()), CARD.splitlines().index("resources:") + 2,
        ])

    def test_file_uri_never_probes_target_and_is_omitted(self):
        snapshot = Mock(spec=stacks.Snapshot)
        card = CARD.replace(
            'resources:\n  - {kind: docs, label: Handbook, target: "https://docs.example.org/relay"}\n',
            "",
        ) + """
<!-- lb-stack:resources -->

- docs: [Local](file://localhost/example/synthetic.pdf)
- docs: [Local](file:///example/synthetic.pdf)
"""
        result = stacks.project_card(snapshot, {"meadow"}, "stacks/cards/pine.md", card.encode())
        self.assertEqual(result["resources"], [])
        self.assertEqual(snapshot.mock_calls, [])
        with self.assertRaises(stacks.StackError) as raised:
            stacks.project_card(snapshot, {"meadow"}, "stacks/cards/pine.md",
                                card.replace("localhost", "host.example.org").encode())
        self.assertNotIn("/example/synthetic.pdf", str(raised.exception))
        self.assertEqual(snapshot.mock_calls, [])

    def test_relative_body_resource_checks_each_component_and_projects_from_root(self):
        self.write("stacks/cards/pine.md", CARD + """
<!-- lb-stack:resources -->

- docs: [Log](../../projects/meadow.md)
- repo: [Project](../../projects)
""")
        self.assertEqual([r["target"] for r in self.load().cards[0]["resources"]],
                         ["https://docs.example.org/relay", "projects/meadow.md", "projects"])
        (self.root / "stacks/cards/shortcut").symlink_to(self.root / "projects")
        self.write("stacks/cards/pine.md", CARD + """
<!-- lb-stack:resources -->

- docs: [Log](shortcut/../pine.md)
""")
        self.assert_invalid("PATH_UNSAFE")

    def test_explicit_marker_in_code_and_blockquotes_is_inert(self):
        self.write("stacks/cards/pine.md", CARD + """
```md
<!-- lb-stack:resources -->

- invalid: [Example](file:///example/missing)
```

> <!-- lb-stack:resources -->
>
> - docs: [Ordinary](https://docs.example.org/quoted)
""")
        self.assertEqual(len(self.load().cards[0]["resources"]), 1)

    def test_recheck_reports_changed_source_bytes(self):
        snapshot = stacks.Snapshot(self.fd)
        stacks.load(snapshot)
        self.write("stacks/cards/pine.md", CARD.replace("Pine", "Pine Relay"))
        with self.assertRaises(stacks.StackError) as raised:
            snapshot.recheck()
        self.assertEqual(raised.exception.status, "conflict")

    def test_search_combines_normalized_terms_and_exact_filters(self):
        cards = self.load().cards
        self.assertEqual(stacks.find(cards, "ＷＯＯＤ events", True, ("events", "local"),
                                     "pine-labs", "docs"), cards)
        self.assertFalse(stacks.find(cards, "wood", True, ("event",), "pine-labs", "docs"))
        self.assertFalse(stacks.find(cards, "wood without-match", False, (), None, None))
        self.assertEqual(stacks.resources(cards, "pine", "docs")[0]["card_id"], "pine")
        self.assertFalse(stacks.resources(cards, "wood relay", "docs"))

    def test_coverage_and_ready_are_independent(self):
        cases = ((0, 0, 0), (1, 0, 1), (2, 0, 2), (1, 1, 3),
                 (1, 2, 4), (0, 3, 5), (5, 6, 5))
        for trial, verified, expected in cases:
            with self.subTest(trial=trial, verified=verified):
                self.assertEqual(stacks.score(trial, verified), expected)
        self.assertTrue(self.load().cards[0]["ready"])
        for flag in ("adopted", "lightweight", "event_driven"):
            self.write("stacks/cards/pine.md", CARD.replace(f"{flag}: true", f"{flag}: false"))
            card = self.load().cards[0]
            self.assertEqual(card["score"], 3)
            self.assertFalse(card["ready"])


class UseTests(unittest.TestCase):
    def edit(self, data):
        return stacks.edit_use(data, 'pine.md', 'meadow', 'trial', 'a: #b')

    def test_preserves_bytes(self):
        data = CARD.replace('\n', '\r\n').encode()
        self.assertEqual(self.edit(data),data.replace(b'verified',b'trial').replace(b'Receipt accepted.',b'"a: #b"'))
        self.assertEqual(self.edit(self.edit(data)),self.edit(data))

    def test_append(self):
        data = CARD.replace('meadow','other').encode()
        self.assertIn(b'log_id: other', self.edit(data))
        self.assertEqual(self.edit(data).count(b'meadow'),1)

    def test_reject_duplicates(self):
        with self.assertRaises(stacks.StackError):
            self.edit(CARD.replace('uses:', 'uses: []\nuses:').encode())

    def test_reject_stale(self):
        from logbook_cli.services.stack_use import confirm
        with self.assertRaises(stacks.StackError):
            confirm("old","new")

    def test_refresh(self):
        from logbook_cli.services.stack_build import stale_outputs
        snapshot = Mock()
        snapshot.read.return_value = b"old"
        self.assertEqual(stale_outputs(snapshot, {"index": b"new"}), ["index"])
        self.assertFalse(stale_outputs(snapshot, {"index": b"old"}))
