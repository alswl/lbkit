"""Unit checks of deterministic output and the per-file publisher."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from logbook_cli.services import stack_build, stacks


class BuildTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / "stacks"
        self.folder.mkdir()
        self.fd = os.open(self.root, stacks.DIR_FLAGS)
        self.addCleanup(os.close, self.fd)

    def test_render_preserves_marker_lines_and_manual_bytes(self):
        prefix = b"# Note\r\n\r\n" + stacks.BEGIN + b"\r\n"
        suffix = stacks.END + b"\r\n\r\nKeep this.\r\n"
        data = prefix + b"old\r\n" + suffix
        readme = stacks.readme_source(stacks.Snapshot(self.fd), data)
        card = {"id": "pine", "score": 3, "ready": True}
        output = stack_build.render(stacks.Sources([card], readme))[stacks.README]
        self.assertEqual(output, prefix + b"| Card | Score | Ready |\n| --- | --- | --- |\n"
                         b"| [pine](cards/pine.md) | 3 | yes |\n" + suffix)

    def test_fenced_markers_are_manual_and_unclosed_fence_refuses_append(self):
        fenced = b"```md\n" + stacks.BEGIN + b"\n" + stacks.END + b"\n"
        snapshot = stacks.Snapshot(self.fd)
        with self.assertRaises(stacks.StackError) as raised:
            stacks.readme_source(snapshot, fenced)
        self.assertEqual(raised.exception.diagnostic.code, "MARKER_INVALID")
        readme = stacks.readme_source(snapshot, fenced + b"```\n")
        self.assertIsNone(readme.region)

    def test_stale_comparison_and_noop_publish(self):
        readme = self.folder / "README.md"
        readme.write_bytes(b"current")
        snapshot = stacks.Snapshot(self.fd)
        self.assertEqual(stack_build.stale_outputs(snapshot, {stacks.README: b"current"}), [])
        self.assertEqual(stack_build.stale_outputs(snapshot, {stacks.INDEX: b"{}"}), [stacks.INDEX])
        before = readme.stat()
        with stack_build.writer(snapshot) as fd:
            stack_build.publish(snapshot, fd, {stacks.README: b"current"}, [], [])
        self.assertEqual(readme.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(readme.stat().st_ino, before.st_ino)

    def test_partial_failure_preserves_reported_publication_and_no_staging_files(self):
        snapshot = stacks.Snapshot(self.fd)
        outputs = {stacks.README: b"new readme", stacks.INDEX: b"new index"}
        stale = stack_build.stale_outputs(snapshot, outputs)
        updated = []
        replace = os.replace

        def fail_index(src, dst, **kwargs):
            if dst == "index.json":
                raise OSError("injected failure")
            return replace(src, dst, **kwargs)

        with stack_build.writer(snapshot) as fd, patch.object(os, "replace", fail_index):
            with self.assertRaises(OSError):
                stack_build.publish(snapshot, fd, outputs, stale, updated)
        self.assertEqual(updated, [stacks.README])
        self.assertEqual((self.folder / "README.md").read_bytes(), outputs[stacks.README])
        self.assertEqual([path.name for path in self.folder.iterdir()], ["README.md"])

    def test_changed_second_preimage_stops_before_second_replace(self):
        snapshot = stacks.Snapshot(self.fd)
        outputs = {stacks.README: b"new readme", stacks.INDEX: b"new index"}
        stale = stack_build.stale_outputs(snapshot, outputs)
        updated = []
        replace = os.replace

        def change_index(src, dst, **kwargs):
            replace(src, dst, **kwargs)
            if dst == "README.md":
                (self.folder / "index.json").write_bytes(b"concurrent bytes")

        with stack_build.writer(snapshot) as fd, patch.object(os, "replace", change_index):
            with self.assertRaises(stacks.StackError) as raised:
                stack_build.publish(snapshot, fd, outputs, stale, updated)
        self.assertEqual(raised.exception.status, "conflict")
        self.assertEqual(updated, [stacks.README])
        self.assertEqual((self.folder / "index.json").read_bytes(), b"concurrent bytes")
