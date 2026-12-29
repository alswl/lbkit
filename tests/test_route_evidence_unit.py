import json
import unittest

from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services.route_evidence import (
    active_records,
    merge_evidence,
    parse_evidence,
    replace_evidence,
)


class RouteEvidenceTests(unittest.TestCase):
    def test_adjacent_h2_preserves_legacy_history_and_neighbor_on_append(self):
        from logbook_cli.services.route_evidence import merge_evidence

        old = {
            "run_ref": "run", "confirmations": [{"source": {"ref": "legacy"}}],
            "observations": [], "grants": [],
        }
        prefix = "# Thinking\n\nKeep this.\n\n"
        neighbor = "##\tNeighbor\n\nKeep this too.\n"
        original = replace_evidence(prefix, old).rstrip() + "\n" + neighbor
        previous = parse_evidence(original)
        self.assertEqual(previous, old)
        new = {**old, "confirmations": [*old["confirmations"], {"source": "review"}]}
        changed = replace_evidence(original, merge_evidence(previous, new, "run"))
        self.assertEqual(parse_evidence(changed), new)
        self.assertTrue(changed.startswith(prefix))
        self.assertTrue(changed.endswith(neighbor))

    def test_inspection_prose_recovery_never_masks_damaged_or_duplicate_evidence(self):
        path = "/example/thinking.md"
        diagnostics = []
        heading = "## 路线确认与预检\n"
        prefix = "# Thinking\n" + "\n" * 40 + heading + "Ordinary prose.\n\n"
        value = {"run_ref": "run", "confirmations": [], "observations": [], "grants": []}
        block = f"```json\n{json.dumps(value)}\n```\n"
        suffix = "Extra note.\n## Other\n"
        self.assertEqual(
            parse_evidence(prefix + block + suffix, path=path, on_format_error=diagnostics.append),
            value,
        )
        self.assertEqual(len(diagnostics), 2)
        self.assertIn(f"{path}:43:", str(diagnostics[0]))
        self.assertIn(f"{path}:48:", str(diagnostics[1]))
        for content, message in (
            (block.replace('"run"', ""), "invalid route readiness evidence JSON"),
            (block.replace('"run"', '"run", "run_ref": "duplicate"'), "invalid route readiness evidence JSON"),
            (block + block, "expected one fenced"),
            (block + heading + block, "duplicate route readiness evidence sections"),
        ):
            diagnostics.clear()
            with self.subTest(message=message), self.assertRaisesRegex(LbError, message):
                parse_evidence(prefix + content, path=path, on_format_error=diagnostics.append)
            self.assertEqual(diagnostics, [])

    def test_missing_section_is_empty(self):
        self.assertIsNone(parse_evidence("# Thinking\n\nNotes\n"))

    def test_round_trip_preserves_surrounding_content(self):
        text = "# Thinking\n\nKeep me.\n\n## Other\n\nHuman note.\n"
        evidence = {
            "run_ref": "sample",
            "confirmations": [],
            "observations": [],
            "grants": [],
        }
        changed = replace_evidence(text, evidence)
        self.assertEqual(parse_evidence(changed), evidence)
        self.assertIn("Keep me.\n\n## Other\n\nHuman note.", changed)
        self.assertEqual(replace_evidence(changed, evidence), changed)

    def test_duplicate_and_invalid_sections_are_rejected(self):
        section = "## 路线确认与预检\n\n```json\n{}\n```\n"
        with self.assertRaises(LbError):
            parse_evidence(section + section)
        with self.assertRaises(LbError):
            parse_evidence(section)

    def test_preserves_crlf(self):
        value = {"run_ref": "x", "confirmations": [], "observations": [], "grants": []}
        changed = replace_evidence("# Thinking\r\n", value)
        self.assertNotIn("\n", changed.replace("\r\n", ""))
        self.assertEqual(parse_evidence(changed), value)

    def test_update_retains_historical_records_and_checks_run(self):
        from logbook_cli.services.route_evidence import merge_evidence

        base = {
            "run_ref": "run",
            "confirmations": [{"source": "first"}],
            "observations": [],
            "grants": [],
        }
        self.assertEqual(merge_evidence(base, base, "run"), base)
        with self.assertRaises(LbError):
            merge_evidence(base, {**base, "confirmations": []}, "run")
        with self.assertRaises(LbError):
            merge_evidence(None, base, "different")
        with self.assertRaisesRegex(LbError, "history changed"):
            merge_evidence(
                {**base, "confirmations": [{"source": "first", "detail": True}]},
                {**base, "confirmations": [{"source": "first", "detail": 1}]},
                "run",
            )

    def test_new_readiness_sources_must_be_nonempty_strings(self):
        from logbook_cli.services.route_evidence import merge_evidence

        base = {
            "run_ref": "run",
            "confirmations": [],
            "observations": [],
            "grants": [],
        }
        for kind in ("confirmations", "observations", "grants"):
            valid = {**base, kind: [{"source": "verified fixture source"}]}
            result = merge_evidence(None, valid, "run")
            if kind == "observations":
                self.assertIn("id", result[kind][0])
                self.assertEqual(merge_evidence(result, valid, "run"), result)
            else:
                self.assertEqual(result, valid)
            for record in (
                {"source": {"kind": "human_instruction", "ref": "fixture source"}},
                {"source": " \t "},
                {},
            ):
                with self.subTest(kind=kind, record=record):
                    proposed = {**base, kind: [record]}
                    with self.assertRaisesRegex(LbError, "source") as refused:
                        merge_evidence(None, proposed, "run")
                    self.assertEqual(refused.exception.code, EXIT_REFUSED)

    def test_bad_new_source_never_reaches_thinking_editor(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch

        from logbook_cli.services.route_evidence import update_evidence

        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            thinking = root / "thinking.md"
            original = b"# Thinking\n\nKeep this note.\n"
            thinking.write_bytes(original)
            doc = SimpleNamespace(root=root, path=root / "log.md")
            run = {"identity": {
                "run_id": "run", "log_path": "log.md",
                "document_paths": ["log.md", "thinking.md"],
            }}
            proposed = {
                "run_ref": "run",
                "confirmations": [
                    {"source": {"kind": "human_instruction", "ref": "fixture"}}
                ],
                "observations": [],
                "grants": [],
            }
            with (
                patch("logbook_cli.unified.locate", return_value=(None, run)),
                patch("logbook_cli.repository.sync_status", return_value="synced"),
                patch("logbook_cli.repository.edit_document") as edit,
            ):
                for dry_run in (True, False):
                    with self.subTest(dry_run=dry_run):
                        with self.assertRaisesRegex(LbError, "source"):
                            update_evidence(
                                doc, "thinking.md", proposed, dry_run=dry_run
                            )
                        self.assertEqual(thinking.read_bytes(), original)
                edit.assert_not_called()

    def test_legacy_invalid_source_remains_readable_as_history(self):
        from logbook_cli.services.route_evidence import merge_evidence

        old = {
            "run_ref": "run",
            "confirmations": [{"id": "older", "source": {"ref": "old evidence"}}],
            "observations": [],
            "grants": [],
        }
        stored = replace_evidence("# Thinking\n", old)
        self.assertEqual(parse_evidence(stored), old)
        replacement = {
            "id": "new",
            "supersedes": "older",
            "source": "recovered evidence",
        }
        proposed = {**old, "confirmations": [*old["confirmations"], replacement]}
        self.assertEqual(merge_evidence(old, proposed, "run"), proposed)

    def test_explicit_replacement_must_target_same_scope(self):
        from logbook_cli.services.route_evidence import active_records

        original = {"id": "old", "task_id": "A", "object": "snapshot"}
        replacement = {**original, "id": "new", "supersedes": "old"}
        self.assertEqual(
            active_records("observations", [original, replacement]), [replacement]
        )
        with self.assertRaises(LbError):
            active_records("observations", [original, {**replacement, "task_id": "B"}])
        with self.assertRaises(LbError):
            active_records("observations", [original, {**original, "object": "other"}])

    def test_binding_rejects_logbook_and_other_run_document(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace

        from logbook_cli.services.route_evidence import bound_thinking

        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for name in ("log.md", "thinking.md", "other.md"):
                (root / name).touch()
            doc = SimpleNamespace(root=root, path=root / "log.md")
            identity = {"log_path": "log.md", "document_paths": ["log.md", "thinking.md"]}
            self.assertEqual(
                bound_thinking(doc, identity, "thinking.md"), root / "thinking.md"
            )
            for name in ("log.md", "other.md"):
                with self.assertRaises(LbError):
                    bound_thinking(doc, identity, name)

    def test_read_bound_evidence_uses_project_keys_without_host_fallback(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace

        from logbook_cli.services.route_evidence import (
            bound_thinking,
            read_bound_evidence,
        )

        with TemporaryDirectory() as directory:
            host = Path(directory).resolve()
            project = host / "project"
            records = project / "records"
            records.mkdir(parents=True)
            (project / "mind.yaml").touch()
            log = project / "log.md"
            thinking = records / "thinking.md"
            identity = {
                "run_id": "run", "log_path": "log.md",
                "document_paths": ["log.md", "records/thinking.md"],
            }
            evidence = {"run_ref": "run", "observations": [], "confirmations": [], "grants": []}
            body = replace_evidence("# Thinking\n", evidence)
            thinking.write_text(body)
            (host / "records").mkdir()
            (host / "records/thinking.md").write_text(body)
            for root, argument in ((host, "project/records/thinking.md"), (project, "records/thinking.md")):
                doc = SimpleNamespace(root=root, path=log)
                self.assertEqual(read_bound_evidence(doc, identity), evidence)
                self.assertEqual(bound_thinking(doc, identity, argument), thinking)
                self.assertEqual(bound_thinking(doc, identity, str(thinking)), thinking)
            doc = SimpleNamespace(root=host, path=log)
            with self.assertRaisesRegex(LbError, "--thinking.*outside the Logbook project"):
                bound_thinking(doc, identity, "records/thinking.md")
            thinking.unlink()
            with self.assertRaisesRegex(LbError, r"identity.document_paths.*records/thinking.md.*does not exist"):
                read_bound_evidence(doc, identity)
            thinking.symlink_to(host / "records/thinking.md")
            with self.assertRaisesRegex(LbError, "identity.document_paths.*escapes the root"):
                read_bound_evidence(doc, identity)
            thinking.unlink()
            thinking.write_text(body)
            (records / "mind.yaml").touch()
            with self.assertRaisesRegex(LbError, "identity.document_paths.*outside the Logbook project"):
                read_bound_evidence(doc, identity)

    def test_update_checks_input_key_shape_without_reading_candidate_files(self):
        import hashlib
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch

        from logbook_cli.services.route_evidence import update_evidence

        with TemporaryDirectory() as directory:
            host = Path(directory).resolve()
            project = host / "project"
            project.mkdir()
            (project / "mind.yaml").touch()
            (project / "candidate").write_bytes(b"snapshot")
            doc = SimpleNamespace(root=host, path=project / "log.md")
            identity = {
                "run_id": "run", "log_path": "log.md",
                "document_paths": ["log.md", "thinking.md"],
            }
            digest = hashlib.sha256(b"snapshot").hexdigest()
            previous = {
                "run_ref": "run", "confirmations": [], "grants": [],
                "observations": [{"source": "fixture", "inputs": {"project/candidate": digest}}],
            }
            thinking = project / "thinking.md"
            thinking.write_text(replace_evidence("# Thinking\n", previous))
            with (
                patch("logbook_cli.unified.locate", return_value=(None, {"identity": identity})),
                patch("logbook_cli.repository.sync_status", return_value="synced"),
                patch("logbook_cli.repository.edit_document") as edit,
            ):
                observation = {
                    "source": "preflight",
                    "object": "inputs/build.txt",
                    "clear_when": "restore the input file",
                    "inputs": {"inputs/build.txt": digest, "candidate": "0" * 64},
                }
                for dry_run in (True, False):
                    for status in ("blocked", "unverified", "not_applicable", "ready"):
                        with self.subTest(dry_run=dry_run, status=status):
                            proposed = {**previous, "observations": [
                                *previous["observations"], {**observation, "status": status},
                            ]}
                            update_evidence(doc, "project/thinking.md", proposed, dry_run=dry_run)
                            self.assertEqual(
                                parse_evidence(edit.call_args.args[1]),
                                merge_evidence(previous, proposed, "run"),
                            )
                            self.assertIs(edit.call_args.args[2], dry_run)
                edit.reset_mock()
                for key in ("../candidate", str(project / "candidate"), "./candidate"):
                    with self.subTest(key=key), self.assertRaises(LbError) as error:
                        invalid = {**previous, "observations": [
                            *previous["observations"], {**observation, "inputs": {key: digest}},
                        ]}
                        update_evidence(doc, "project/thinking.md", invalid, dry_run=True)
                    for part in ("observations.inputs", key, str(project), "project-relative"):
                        self.assertIn(part, str(error.exception))
                edit.assert_not_called()

    def test_observation_action_is_optional_and_only_applies_to_task_observations(self):
        value = {
            "run_ref": "run",
            "confirmations": [],
            "observations": [],
            "grants": [],
        }
        task = {"task_id": "A", "status": "ready"}
        for row in (
            task,
            {**task, "action": "dispatch"},
            {**task, "action": "takeover"},
        ):
            history = {**value, "observations": [row]}
            self.assertEqual(
                parse_evidence(replace_evidence("# Thinking\n", history)), history
            )
        for row in (
            {**task, "action": None},
            {**task, "action": "other"},
            {"scope": "route", "action": "dispatch"},
            {**task, "scope": "route", "action": "dispatch"},
        ):
            with self.subTest(row=row), self.assertRaises(LbError):
                replace_evidence("# Thinking\n", {**value, "observations": [row]})

    def test_observations_cannot_replace_records_for_another_action(self):
        from logbook_cli.services.route_evidence import active_records

        original = {
            "id": "old",
            "task_id": "A",
            "object": "snapshot",
            "action": "dispatch",
        }
        replacement = {**original, "id": "new", "supersedes": "old"}
        self.assertEqual(
            active_records("observations", [original, replacement]), [replacement]
        )
        for row in (
            {**replacement, "action": "takeover"},
            {key: value for key, value in replacement.items() if key != "action"},
        ):
            with self.subTest(row=row), self.assertRaises(LbError):
                active_records("observations", [original, row])

    def test_legacy_replacement_preserves_history_and_is_idempotent(self):
        old = {
            "task_id": "A", "action": "takeover", "status": "ready",
            "route_ref": "route", "criteria_digest": "0" * 64,
            "skills": [], "source": "previous check",
        }
        previous = {
            "run_ref": "run", "confirmations": [], "grants": [],
            "observations": [old],
        }
        revised = {
            **old, "supersedes_legacy": 1, "criteria_digest": "1" * 64,
            "source": "current check",
        }
        proposed = {**previous, "observations": [old, revised]}
        saved = merge_evidence(previous, proposed, "run")
        historical, current = saved["observations"]
        self.assertEqual(historical, old)
        self.assertNotIn("id", historical)
        self.assertRegex(current["id"], r"^obs-[0-9a-f]{64}$")
        self.assertEqual(current, {**revised, "id": current["id"]})
        self.assertEqual(active_records("observations", saved["observations"]), [current])
        self.assertEqual(merge_evidence(previous, proposed, "run"), saved)
        self.assertEqual(merge_evidence(saved, proposed, "run"), saved)
        self.assertEqual(
            merge_evidence(saved, {**saved, "observations": [old, current, revised]}, "run"),
            saved,
        )
        later = {**old, "id": "next", "supersedes": current["id"]}
        self.assertEqual(active_records("observations", [old, current, later]), [later])
        duplicate_update = {**proposed, "observations": [old, revised, revised, later]}
        extended = merge_evidence(previous, duplicate_update, "run")
        self.assertEqual(extended["observations"], [old, current, later])
        self.assertEqual(merge_evidence(extended, duplicate_update, "run"), extended)
        with self.assertRaisesRegex(LbError, "history changed"):
            merge_evidence(
                saved, {**saved, "observations": [{**old, "id": "retroactive"}, current]}, "run"
            )

    def test_legacy_replacement_rejects_invalid_references_and_scope(self):
        old = {
            "task_id": "A", "action": "takeover", "status": "ready",
            "route_ref": "route", "criteria_digest": "0" * 64,
        }
        revised = {**old, "id": "new", "supersedes_legacy": 1, "criteria_digest": "1" * 64}
        cases = [
            ({**old, "status": "blocked"}, revised),
            ({**old, "id": "old"}, revised),
            ({**old, "machine": "local"}, revised),
            (old, {**revised, "status": "blocked"}),
            (old, {**revised, "action": "dispatch"}),
            (old, {**revised, "task_id": "B"}),
            (old, {**revised, "route_ref": "another route"}),
            (old, {**revised, "criteria_digest": old["criteria_digest"]}),
            (old, {**revised, "supersedes": "old"}),
            *[(old, {**revised, "supersedes_legacy": ref}) for ref in (0, -1, 2, 3, True, "1")],
        ]
        for target, replacement in cases:
            with self.subTest(target=target, replacement=replacement):
                with self.assertRaisesRegex(LbError, "legacy replacement") as error:
                    active_records("observations", [target, replacement])
                self.assertEqual(error.exception.code, EXIT_REFUSED)
        with self.assertRaisesRegex(LbError, "legacy replacement"):
            active_records("observations", [old, revised, {**revised, "id": "another"}])

    def test_legacy_replacement_preserves_selector_presence_and_json_type(self):
        old = {
            "task_id": "A", "action": "takeover", "status": "ready",
            "route_ref": "route", "criteria_digest": "0" * 64,
        }
        revised = {**old, "id": "new", "supersedes_legacy": 1, "criteria_digest": "1" * 64}
        for field in ("machine", "candidate_ref", "scope", "object", "actor", "check_id", "subject_id"):
            for first, second in (({}, {field: None}), ({field: None}, {}), ({field: True}, {field: 1})):
                with self.subTest(field=field, first=first, second=second):
                    with self.assertRaisesRegex(LbError, "legacy replacement"):
                        active_records("observations", [old | first, revised | second])

        later = {**old, "id": "next", "supersedes": revised["id"]}
        with self.assertRaisesRegex(LbError, "same scope"):
            active_records(
                "observations", [old | {"machine": None}, revised | {"machine": None}, later]
            )

    def test_legacy_replacement_checks_actual_logbook_criteria_before_edit(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from logbook_cli.repository import markdown_document
        from logbook_cli.services.route_evidence import update_evidence
        from logbook_cli.task_identity import criteria, lookup

        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            log = root / "log.md"
            thinking = root / "thinking.md"
            log_text = b"# Work\n\n## Stage 1\n\n- [ ] Task\n    <!-- lb-task A -->\n"
            doc = markdown_document(log_text, log, root)
            current = criteria(lookup(doc, "A")[0])
            old = {
                "task_id": "A", "action": "takeover", "status": "ready",
                "route_ref": "route", "criteria_digest": current,
                "expires_at": "2020-01-01T00:00:00Z", "source": "prior check",
            }
            previous = {
                "run_ref": "run", "confirmations": [], "grants": [],
                "observations": [old],
            }
            initial = replace_evidence("# Thinking\n", previous)
            thinking.write_text(initial)
            revised = {
                "id": "new", "supersedes_legacy": 1, "criteria_digest": "1" * 64,
                "status": "ready", "skills": [], "source": "new check",
                "task_id": "A", "route_ref": "route", "action": "takeover",
            }
            later = {
                **{key: value for key, value in revised.items() if key != "supersedes_legacy"},
                "id": "later", "supersedes": "new", "criteria_digest": current,
            }
            run = {"identity": {
                "run_id": "run", "log_path": "log.md",
                "document_paths": ["log.md", "thinking.md"],
            }}
            proposed = {**previous, "observations": [old, revised, later]}
            with (
                patch("logbook_cli.unified.locate", return_value=(None, run)),
                patch("logbook_cli.repository.sync_status", return_value="synced"),
                patch("logbook_cli.repository.edit_document") as edit,
            ):
                for dry_run in (True, False):
                    with self.subTest(dry_run=dry_run):
                        with self.assertRaisesRegex(LbError, "current Task criteria") as error:
                            update_evidence(doc, "thinking.md", proposed, dry_run)
                        self.assertEqual(error.exception.code, EXIT_REFUSED)
                edit.assert_not_called()
            self.assertEqual(thinking.read_text(), initial)

    def test_legacy_replacement_replay_survives_later_criteria_changes(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from logbook_cli.repository import markdown_document
        from logbook_cli.services.route_evidence import update_evidence
        from logbook_cli.task_identity import criteria, lookup

        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            log = root / "log.md"
            thinking = root / "thinking.md"
            log_text = b"# Work\n\n## Stage 1\n\n- [ ] Task\n    <!-- lb-task A -->\n"
            doc = markdown_document(log_text, log, root)
            old = {
                "task_id": "A", "action": "takeover", "status": "ready",
                "route_ref": "route", "criteria_digest": "0" * 64, "source": "prior check",
            }
            previous = {
                "run_ref": "run", "confirmations": [], "grants": [],
                "observations": [old],
            }
            thinking.write_text(replace_evidence("# Thinking\n", previous))
            revised = {
                **old, "supersedes_legacy": 1, "criteria_digest": criteria(lookup(doc, "A")[0]),
                "skills": [], "source": "new check",
            }
            run = {"identity": {
                "run_id": "run", "log_path": "log.md",
                "document_paths": ["log.md", "thinking.md"],
            }}
            with (
                patch("logbook_cli.unified.locate", return_value=(None, run)),
                patch("logbook_cli.repository.sync_status", return_value="synced"),
                patch("logbook_cli.repository.edit_document") as edit,
            ):
                for invalid in (
                    {**revised, "criteria_digest": "1" * 64},
                    {**revised, "task_id": "missing"},
                ):
                    # Keep both rows in the same scope to isolate the lookup and digest checks.
                    target = {**old, "task_id": invalid["task_id"]}
                    history = {**previous, "observations": [target]}
                    thinking.write_text(replace_evidence("# Thinking\n", history))
                    with self.assertRaisesRegex(LbError, "current Task criteria|unknown task ID"):
                        update_evidence(
                            doc, "thinking.md", {**history, "observations": [target, invalid]}
                        )
                edit.assert_not_called()
                thinking.write_text(replace_evidence("# Thinking\n", previous))
                proposed = {**previous, "observations": [old, revised]}
                update_evidence(doc, "thinking.md", proposed)
                self.assertIs(edit.call_args.kwargs["source_document"], doc)
                saved = edit.call_args.args[1]
                thinking.write_text(saved)

                changed_doc = markdown_document(log_text.replace(b"Task", b"Changed Task"), log, root)
                update_evidence(changed_doc, "thinking.md", proposed)
                self.assertIsNone(edit.call_args.kwargs["source_document"])
                self.assertEqual(edit.call_args.args[1], saved)
                history = parse_evidence(saved)["observations"]
                self.assertEqual(active_records("observations", history), history[1:])

    def test_quoted_heading_inside_fence_is_ordinary_prose(self):
        text = "# Thinking\n\n```markdown\n## 路线确认与预检\n```\n"
        self.assertIsNone(parse_evidence(text))
