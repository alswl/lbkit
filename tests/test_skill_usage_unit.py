"""Isolated usage validation, history selection and protected writer tests."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from logbook_cli import legacy_migration
from logbook_cli.document import LbError
from logbook_cli.repository import event_context
from logbook_cli.services import skill_capabilities as service


def payload(**changes):
    return dict(id='return-one', task_id='A', skill='demo', state='observed',
                outcome='effective', basis='Worker alpha: artifact and verifier references',
                at='2025-01-01T00:00:00Z', **changes)


class UsageValidationTest(TestCase):
    def test_states_remain_distinct(self):
        for state in ('declared', 'not-used', 'invoked', 'observed'):
            data = payload()
            data.update(state=state, outcome='unknown')
            service.validate_usage_payload(data)
        data.update(state='invoked', outcome='effective')
        with self.assertRaises(ValueError):
            service.validate_usage_payload(data)

    def test_persisted_time_has_no_wall_clock_dependency(self):
        data = payload()
        data['at'] = '2999-01-01T00:00:00Z'
        with patch.object(service.records, 'observed', side_effect=AssertionError):
            service.validate_usage_payload(data, persisted=True)
        with self.assertRaises(LbError):
            service.validate_usage_payload(data)
        data['at'] = '2025-01-01'
        with self.assertRaises(ValueError):
            service.validate_usage_payload(data, persisted=True)

    def test_exact_seven_field_input_is_retained(self):
        service.validate_usage_payload(payload())
        with self.assertRaises(ValueError):
            service.validate_usage_payload([payload()])
        with self.assertRaises(ValueError):
            service.validate_usage_payload({**payload(), 'unexpected': True})


class UsageHistoryTest(TestCase):
    def setUp(self):
        self.row = {**payload(), 'log': 'docs/work.md', 'definition_digest': 'a' * 64}
        self.doc = SimpleNamespace(markdown_authority=True, root=Path('/synthetic'),
                                   path=Path('/synthetic/projects/demo/docs/work.md'))
        self.target = SimpleNamespace(path=Path('/synthetic/projects/demo/thinking/work.md'),
                                      legacy_history={}, legacy_metadata={})
        self.run = {'identity': {'run_id': 'one', 'log_path': 'docs/work.md'}, 'skill_usage': {}}
        path = self.doc.root / 'projects/demo/lb/work.json'
        self.enterContext(patch.object(service.unified, 'locate', return_value=(path, self.run)))
        self.key = self.enterContext(patch.object(service.unified, 'companion_key',
                                                  return_value='thinking/work.md'))

    def rows(self):
        self.target.run_event_context = event_context(self.run, 'thinking/work.md')
        return service.usage_rows(self.doc, self.target)

    def test_project_key_selects_native_stream(self):
        self.run['skill_usage']['thinking/work.md'] = {'return-one': self.row}
        self.assertEqual(self.rows(), [self.row])
        self.key.assert_called_once()

    def test_retained_same_id_conflict_is_refused(self):
        self.target.legacy_history = {'skill-usage': {'return-one': self.row}}
        self.run['skill_usage']['thinking/work.md'] = {
            'return-one': {**self.row, 'task_id': 'other'}}
        with self.assertRaisesRegex(LbError, 'conflicts'):
            self.rows()

    def test_identical_retained_copy_deduplicates(self):
        self.target.legacy_history = {'skill-usage': {'return-one': self.row}}
        self.target.legacy_metadata = {'skill-usage': {'return-one': self.row}}
        self.run['skill_usage']['thinking/work.md'] = {'return-one': self.row}
        self.assertEqual(self.rows(), [self.row])

    def test_conflicting_retained_copies_refuse(self):
        self.target.legacy_history = {'skill-usage': {'return-one': self.row}}
        self.target.legacy_metadata = {'skill-usage': {'return-one': {**self.row, 'skill': 'other'}}}
        with self.assertRaisesRegex(LbError, 'conflicting'):
            self.rows()

    def test_host_relative_history_matches_project_key_after_root_change(self):
        self.run['legacy_migration'] = {'sources': {'projects/demo/lb/work.md.json': 'a' * 64}}
        host_row = dict(self.row, log='projects/demo/docs/work.md')
        self.target.legacy_history = {'skill-usage': {'return-one': host_row}}
        self.target.legacy_metadata = {'skill-usage': {'return-one': self.row}}
        self.run['skill_usage']['thinking/work.md'] = {'return-one': self.row}
        for root in (Path('/synthetic'), Path('/synthetic/projects/demo')):
            with self.subTest(root=root):
                self.doc.root = root
                self.assertEqual(self.rows(), [self.row])
                self.assertEqual(host_row['log'], 'projects/demo/docs/work.md')

    def test_unrelated_or_noncanonical_log_path_cannot_claim_a_retained_id(self):
        self.run['legacy_migration'] = {'sources': {'projects/demo/lb/work.md.json': 'a' * 64}}
        for log in ('docs/work.md', 'projects/other/docs/work.md', 'projects/demo/../demo/docs/work.md',
                    'other/projects/demo/docs/work.md', 'projects/demo/docs/else.md'):
            with self.subTest(log=log), self.assertRaisesRegex(LbError, 'Logbook'):
                self.target.legacy_history = {'skill-usage': {'return-one': dict(self.row, log=log)}}
                self.rows()

    def test_host_relative_history_cannot_hide_conflicting_native_copy(self):
        self.run['legacy_migration'] = {'sources': {'projects/demo/lb/work.md.json': 'a' * 64}}
        self.target.legacy_history = {'skill-usage': {
            'return-one': dict(self.row, log='projects/demo/docs/work.md')}}
        self.run['skill_usage']['thinking/work.md'] = {
            'return-one': dict(self.row, basis='Different evidence')}
        with self.assertRaisesRegex(LbError, 'conflicts'):
            self.rows()

    def test_lock_is_acquired_before_writer_reloads(self):
        entered = []
        class Lock:
            def __enter__(self):
                entered.append('locked')
            def __exit__(self, *args):
                return False
        with patch.object(service.dispatches, 'documents', return_value=(self.doc, self.target)), \
                patch.object(service.unified, 'writer', return_value=Lock()), \
                patch.object(service, '_record_usage', side_effect=lambda *args: entered.copy()):
            result = service.record_usage('root', 'log', 'thinking', 'input', 'token', False)
        self.assertEqual(result, ['locked'])

    def test_legacy_log_selection_keeps_original_root_relative_identity(self):
        self.doc.markdown_authority = False
        self.assertEqual(service.usage_log(self.doc), 'projects/demo/docs/work.md')

    def test_unified_log_selection_uses_project_identity(self):
        with patch.object(service.state, 'section', return_value='docs/work.md'):
            self.assertEqual(service.usage_log(self.doc), 'docs/work.md')


class UnifiedUsageWriterTest(TestCase):
    def setUp(self):
        import json
        from contextlib import nullcontext
        from unittest.mock import Mock

        self.data = payload()
        self.root = Path('/synthetic')
        self.doc = SimpleNamespace(root=self.root, path=self.root / 'projects/demo/docs/work.md',
                                   markdown_authority=True, data=b'log')
        self.target = SimpleNamespace(root=self.root, path=self.root / 'projects/demo/thinking/work.md',
                                      token='current', data=b'thinking',
                                      legacy_history={}, legacy_metadata={})
        self.run = {'identity': {'run_id': 'one', 'log_path': 'docs/work.md',
                                'document_paths': ['docs/work.md', 'thinking/work.md']}}
        self.enterContext(patch.object(service.dispatches, 'documents', return_value=(self.doc, self.target)))
        self.enterContext(patch.object(service.dispatches, 'guard'))
        self.enterContext(patch.object(service.unified, 'writer', return_value=nullcontext()))
        path = self.root / 'projects/demo/lb/work.json'
        self.enterContext(patch.object(service.unified, 'locate', return_value=(path, self.run)))
        self.enterContext(patch.object(service.unified, 'companion_key', return_value='thinking/work.md'))
        self.enterContext(patch.object(service.state, 'section', return_value='docs/work.md'))
        self.enterContext(patch.object(service.task_identity, 'lookup'))
        self.file = Mock()
        self.file.read_text.side_effect = lambda: json.dumps(self.data)
        self.enterContext(patch.object(service, 'safe_path', return_value=self.file))
        self.enterContext(patch.object(service.state, 'read_regular',
                                      side_effect=lambda root, path: b'log' if path == self.doc.path else b'thinking'))
        self.definition = self.enterContext(patch.object(service, 'definition', return_value={
            'path': '.agents/skills/demo/SKILL.md', 'definition_digest': 'a'*64}))
        self.publish = self.enterContext(patch.object(service.unified, 'publish_run'))

    def write(self, token='current', preview=False):
        self.target.run_event_context = event_context(self.run, 'thinking/work.md')
        return service.record_usage(self.root, 'log', 'thinking', 'input', token, preview).value

    def test_read_refuses_rows_from_a_newer_snapshot_than_the_token(self):
        self.target.run_event_context = event_context(self.run, 'thinking/work.md')
        self.run['skill_usage'] = {'thinking/work.md': {'return-one': {
            **self.data, 'log': 'docs/work.md', 'definition_digest': 'a'*64}}}
        with self.assertRaisesRegex(LbError, 'Thinking changed'):
            service.usage(self.root, 'log', 'thinking')

    def test_preview_cannot_replace_an_outcome_recorded_during_lookup(self):
        failed = dict(self.data, log='docs/work.md', definition_digest='a'*64, outcome='failed')

        def concurrent_result(*args):
            self.run['skill_usage'] = {'thinking/work.md': {'return-one': failed}}
            return self.definition.return_value

        self.definition.side_effect = concurrent_result
        with self.assertRaisesRegex(LbError, 'Thinking changed'):
            self.write(preview=True)
        self.assertEqual(self.run['skill_usage']['thinking/work.md']['return-one'], failed)
        self.publish.assert_not_called()

    def test_usage_under_another_companion_cannot_be_hidden_or_duplicated(self):
        self.run['identity']['document_paths'].append('prompts/work.md')
        self.run['skill_usage'] = {'prompts/work.md': {'return-one': {
            **self.data, 'log': 'docs/work.md', 'definition_digest': 'a'*64}}}
        self.target.run_event_context = event_context(self.run, 'thinking/work.md')
        with self.assertRaisesRegex(LbError, 'Thinking binding'):
            service.usage(self.root, 'log', 'thinking')
        with self.assertRaisesRegex(LbError, 'Thinking binding'):
            self.write()
        self.publish.assert_not_called()

    def test_write_pins_selected_root_source_and_replay(self):
        result = self.write()
        self.definition.assert_called_once_with(self.root, 'demo')
        self.assertEqual(result['usage']['definition_path'], '.agents/skills/demo/SKILL.md')
        self.assertNotEqual(result['version_token'], 'current')
        self.publish.assert_called_once()
        self.definition.side_effect = AssertionError('replay must not resolve a changed source')
        self.assertTrue(self.write()['replay'])
        self.publish.assert_called_once()

    def test_stale_cas_refuses_before_io_or_publication(self):
        with self.assertRaisesRegex(LbError, 'version token differs'):
            self.write(token='stale')
        self.file.read_text.assert_not_called()
        self.publish.assert_not_called()

    def test_preview_is_limited_to_usage_and_never_publishes(self):
        self.run['unrelated'] = 'private unrelated sentinel'
        result = self.write(preview=True)
        self.assertNotIn('private unrelated sentinel', result['diff'])
        self.publish.assert_not_called()

    def test_progress_and_terminal_conflicts(self):
        self.data.update(state='declared', outcome='unknown')
        self.write()
        self.data['state'] = 'invoked'
        self.write()
        self.data.update(state='observed', outcome='effective', basis='Checked returned artifact')
        self.write()
        self.definition.assert_called_once_with(self.root, 'demo')
        self.assertEqual(self.run['skill_usage']['thinking/work.md']['return-one']['definition_path'],
                         '.agents/skills/demo/SKILL.md')
        self.publish.reset_mock()
        self.data['outcome'] = 'ineffective'
        with self.assertRaisesRegex(LbError, 'immutable'):
            self.write()
        self.data.update(outcome='effective', basis='Different worker attribution')
        with self.assertRaisesRegex(LbError, 'immutable'):
            self.write()
        self.publish.assert_not_called()

    def test_non_use_cannot_be_retried_as_invocation(self):
        self.data.update(state='not-used', outcome='unknown')
        self.write()
        self.data['state'] = 'invoked'
        with self.assertRaisesRegex(LbError, 'contradicts'):
            self.write()

    def test_invocation_cannot_be_retried_as_non_use(self):
        self.data.update(state='invoked', outcome='unknown')
        self.write()
        self.data['state'] = 'not-used'
        with self.assertRaisesRegex(LbError, 'contradicts'):
            self.write()

    def test_incomplete_retained_record_refuses_without_key_error(self):
        self.target.legacy_history = {'skill-usage': {'return-one': {'id': 'return-one'}}}
        with self.assertRaisesRegex(LbError, 'invalid saved usage'):
            self.write()
        self.publish.assert_not_called()

    def test_retained_record_without_optional_source_replays_without_invention(self):
        old = {**self.data, 'log': 'docs/work.md', 'definition_digest': 'a'*64}
        self.target.legacy_history = {'skill-usage': {'return-one': old}}
        self.assertTrue(self.write()['replay'])
        self.definition.assert_not_called()
        self.assertNotIn('definition_path', self.write()['usage'])
        self.data['basis'] = 'Changed evidence'
        with self.assertRaises(LbError):
            self.write()
        self.publish.assert_not_called()

    def test_migrated_host_return_replays_without_rewriting_evidence(self):
        self.run['legacy_migration'] = {'sources': {'projects/demo/lb/work.md.json': 'a' * 64}}
        old = dict(self.data, log='projects/demo/docs/work.md', definition_digest='a'*64)
        self.target.legacy_history = {'skill-usage': {'return-one': old}}
        for preview in (True, False):
            result = self.write(preview=preview)
            self.assertTrue(result['replay'])
            self.assertFalse(result['changed'])
            self.assertEqual(result['usage']['log'], 'docs/work.md')
            self.assertEqual(old['log'], 'projects/demo/docs/work.md')
        self.assertNotIn('skill_usage', self.run)
        self.definition.assert_not_called()
        self.publish.assert_not_called()

    def test_task_rebinding_refuses_publication(self):
        self.write()
        self.publish.reset_mock()
        self.data['task_id'] = 'B'
        with self.assertRaisesRegex(LbError, 'rebound'):
            self.write()
        self.publish.assert_not_called()

    def test_corrupt_native_record_refuses_reliably(self):
        self.run['skill_usage'] = {'thinking/work.md': {'return-one': 'invalid'}}
        with self.assertRaisesRegex(LbError, 'invalid saved usage'):
            self.write()
        self.publish.assert_not_called()


class RetainedSourcesTest(TestCase):
    host = Path('/synthetic')
    project = host / 'projects/demo'
    directory = project / 'lb'

    def test_host_and_project_sources_use_the_same_in_project_files(self):
        for original in (self.host, self.project):
            paths = (self.directory / 'work.md.json', self.directory / 'observations/example.json')
            manifest = {'sources': {path.relative_to(original).as_posix(): 'a'*64 for path in paths}}
            for current in (self.host, self.project):
                with self.subTest(original=original, current=current):
                    self.assertEqual(legacy_migration.retained_source_root(
                        current, self.directory, manifest), original)

    def test_cross_project_traversal_and_mixed_sources_refuse_before_read(self):
        for keys in (['projects/other/lb/work.md.json'], ['../demo/lb/work.md.json'],
                     ['projects/demo/lb/a.json', 'lb/work.md.json'], ['lb/a/b.json'],
                     ['lb/./a.json'], [str(self.directory / 'work.md.json')]):
            manifest = {'sources': {key: 'a'*64 for key in keys}}
            with self.subTest(keys=keys), patch.object(service.state, 'read_regular') as read:
                with self.assertRaisesRegex(LbError, 'invalid retained legacy source location'):
                    legacy_migration.verify_legacy_sources(self.project, self.directory, manifest, {})
                read.assert_not_called()


class DefinitionLookupTest(TestCase):
    def test_selected_root_never_scans_up_or_substitutes_nested_definition(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as directory:
            host = Path(directory).resolve()
            project = host / 'projects/demo'
            project.mkdir(parents=True)
            path = host / '.agents/skills/demo/SKILL.md'
            path.parent.mkdir(parents=True)
            path.write_text('# Host definition\n')
            expected = service.definition(host, 'demo')
            with self.assertRaises(service.MissingDefinition):
                service.definition(project, 'demo')
            nested = project / '.agents/skills/demo/SKILL.md'
            nested.parent.mkdir(parents=True)
            nested.write_text('# Nested definition\n')
            self.assertEqual(service.definition(host, 'demo'), expected)
            self.assertNotEqual(service.definition(project, 'demo')['definition_digest'],
                                expected['definition_digest'])
