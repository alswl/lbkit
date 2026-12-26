import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from logbook_cli.document import LbError
from logbook_cli.repository import edit_document, markdown_document, project_document
from logbook_cli.services import tasks


class ArchiveIdsTests(unittest.TestCase):
    def document(self, text):
        return markdown_document(text.encode(), Path('/repo/work.md'), Path('/repo'))

    def test_visible_archive_lines_across_line_endings(self):
        for nl in ('\n', '\r\n'):
            for ending in ('', nl):
                with self.subTest(nl=nl, ending=ending):
                    text = nl.join(('# Work', '```markdown',
                                    '### Archived Task fenced', '```',
                                    '~~~~', '### Archived Task tilde', '~~~~',
                                    '<!--', '### Archived Task commented', '-->',
                                    '### Archived Task old  <!-- retained -->',
                                    '### Archived Task last')) + ending
                    doc = self.document(text)
                    self.assertEqual(set(doc.metadata['task-archive']), {'old', 'last'})
                    self.assertEqual(doc.data, text.encode())

    def test_comment_in_fence_info_does_not_change_archive_visibility(self):
        for nl in ("\n", "\r\n"):
            for marker in ("~~~", "````"):
                for suffix in ("<!-- example -->", "<!--"):
                    with self.subTest(nl=nl, marker=marker, suffix=suffix):
                        text = nl.join((
                            "# Work", f"{marker}md {suffix}",
                            "### Archived Task example", marker,
                            "### Archived Task reserved",
                        ))
                        doc = self.document(text)
                        self.assertEqual(set(doc.metadata["task-archive"]), {"reserved"})

    def test_adjacent_comments_do_not_expose_hidden_fences_or_archive_ids(self):
        for nl in ("\n", "\r\n"):
            for start in ("<!-- note --> <!--", "<!--" + nl + "--> <!--"):
                with self.subTest(nl=nl, start=start):
                    text = nl.join((
                        "# Work", "## Stage 1", "- [ ] New", "    <!-- lb-task a -->",
                        start, "### Archived Task example", "~~~md", "-->",
                        "### Archived Task a", "```markdown", "History", "```",
                    ))
                    doc = self.document(text)
                    self.assertEqual(set(doc.metadata["task-archive"]), {"a"})
                    with self.assertRaisesRegex(LbError, "archived Task ID cannot be reused: a"):
                        project_document(doc.data, doc.path, doc.root)

    def test_projection_rejects_reused_archive_id(self):
        for nl in ('\n', '\r\n'):
            for ending in ('', nl):
                text = nl.join(('# Work', '## Stage 1', '- [ ] New work',
                                '    <!-- lb-task old -->',
                                '### Archived Task old')) + ending
                with self.subTest(nl=nl, ending=ending), self.assertRaisesRegex(
                    LbError, 'archived Task ID cannot be reused'
                ):
                    project_document(text.encode(), Path('work.md'), Path('.'))

    def test_split_rejects_reserved_ids_before_save(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            request = root / 'split.json'
            request.write_text(json.dumps({
                'task_id': 'current',
                'replacements': [{'id': 'old', 'text': 'New old'},
                                 {'id': 'fresh', 'text': 'Fresh'}],
                'reference_changes': {},
            }))
            for nl in ('\n', '\r\n'):
                for dry_run in (True, False):
                    doc = markdown_document(nl.join((
                        '# Work', '## Stage 1', '- [ ] Current',
                        '    <!-- lb-task current -->',
                        '### Archived Task old', '',
                    )).encode(), root / 'work.md', root)
                    with self.subTest(nl=nl, dry_run=dry_run), patch.object(
                        tasks, 'writable', return_value=doc
                    ), patch.object(tasks, 'save') as save:
                        with self.assertRaisesRegex(LbError, 'replacement IDs must be new'):
                            tasks.replace_bound(str(root), 'work.md', 'split.json',
                                                'owner', None, dry_run)
                        save.assert_not_called()

    def test_edit_rejects_candidate_archive_conflict_before_writes(self):
        doc = self.document('# Work\n## Stage 1\n- [ ] Current\n    <!-- lb-task old -->\n')
        changed = doc.text + '\n### Archived Task old\n'
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run), patch(
                'logbook_cli.unified.writer'
            ) as writer, self.assertRaisesRegex(LbError, 'archived Task ID cannot be reused'):
                edit_document(doc, changed, dry_run)
            writer.assert_not_called()

    def test_sync_conflict_does_not_publish(self):
        from copy import deepcopy

        from logbook_cli.repository import sync_document

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            log = root / 'work.md'
            data = (b'# Work\r\n## Stage 1\r\n- [ ] Old\r\n'
                    b'    <!-- lb-task old -->\r\n\r\n### Archived Task old')
            log.write_bytes(data)
            run = {'identity': {'log_path': 'work.md'}, 'documents': {},
                   'dependency_source': {}, 'execution': {'tasks': {}}}
            graph = {'old': []}
            before = deepcopy(run)
            for dry_run in (True, False):
                with self.subTest(dry_run=dry_run), patch(
                    'logbook_cli.unified.writer'
                ), patch('logbook_cli.unified.locate', return_value=(root / 'run.json', run)), patch(
                    'logbook_cli.services.dependencies.load', return_value=graph
                ), patch('logbook_cli.unified.publish_run') as publish:
                    with self.assertRaisesRegex(LbError, 'archived Task ID cannot be reused: old'):
                        sync_document(root, 'work.md', dry_run)
                    publish.assert_not_called()
                self.assertEqual(run, before)
                self.assertEqual(graph, {'old': []})
                self.assertEqual(log.read_bytes(), data)

    def test_fresh_split_preserves_archive_and_line_endings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / 'split.json').write_text(json.dumps({
                'task_id': 'current',
                'replacements': [{'id': 'fresh', 'text': 'Fresh'},
                                 {'id': 'other', 'text': 'Other'}],
                'reference_changes': {},
            }))
            for nl in ('\n', '\r\n'):
                original = nl.join(('# Work', '## Stage 1', '- [ ] Current',
                                    '    <!-- lb-task current -->', ''))
                history = nl.join(('', '### Archived Task old', '',
                                   '```markdown', 'Historical content', '```', ''))
                doc = markdown_document((original + history).encode(),
                                        root / 'work.md', root)
                with self.subTest(nl=nl), patch.object(
                    tasks, 'writable', return_value=doc
                ), patch.object(tasks, 'save') as save:
                    tasks.replace_bound(str(root), 'work.md', 'split.json',
                                        'owner', None, True)
                    save.assert_called_once()
                    saved_doc, changed, dry_run = save.call_args.args
                    self.assertIs(saved_doc, doc)
                    self.assertTrue(dry_run)
                    self.assertIn(history, changed)
                    self.assertEqual(changed.replace(nl, '').count('\n'), 0)
                    self.assertEqual(doc.data, (original + history).encode())
                    self.assertEqual(set(doc.metadata['task-archive']), {'old', 'current'})
                    archived = doc.metadata['task-archive']['current']
                    self.assertEqual(archived['content'], original.split(nl, 2)[2])
                    self.assertEqual(archived['replacement_ids'], ['fresh', 'other'])
                    self.assertEqual(save.call_args.kwargs['dependency_graph'],
                                     {'fresh': [], 'other': []})
