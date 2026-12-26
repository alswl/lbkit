import unittest
from pathlib import Path
from unittest.mock import patch

from logbook_cli.document import LbError
from logbook_cli.edit import resolve_task
from logbook_cli.repository import markdown_document, project_document
from logbook_cli.task_records import resolution_text


class ResolutionBasisTests(unittest.TestCase):
    def parse(self, text):
        return markdown_document(
            text.encode(), Path("/example/work.md"), Path("/example")
        )

    def test_written_disposition_binds_original_text_and_keeps_id(self):
        for disposition in ("human-cancelled", "not-applicable"):
            doc = self.parse(
                "# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n"
            )
            changed = resolve_task(
                doc, doc.stages[0].tasks[0], disposition, "owner", "reason"
            )
            self.assertEqual(changed.count("<!-- lb-task stable -->"), 1)
            self.assertEqual(changed.count("<!-- lb-task "), 1)
            self.assertTrue(self.parse(changed).stages[0].tasks[0].settled)
            moved = changed.replace("Stage 1", "Stage 2").replace("\n", "\r\n")
            self.assertTrue(self.parse(moved).stages[0].tasks[0].settled)
            stale = changed.replace("[-] A", "[-] B")
            task = self.parse(stale).stages[0].tasks[0]
            self.assertFalse(task.settled)
            self.assertTrue(task.resolution_error)
            with self.assertRaises(LbError):
                project_document(stale.encode(), doc.path, doc.root)

    def test_cancelled_readable_record_also_binds_text(self):
        doc = self.parse("# Work\n## Stage 1\n- [-] A\n")
        value = dict(
            task=doc.stages[0].tasks[0].identity,
            **{"as": "cancelled"},
            decision="owner",
            note="reason",
        )
        body = (
            doc.text
            + "    <!-- lb-task stable -->\n    - Resolution: "
            + resolution_text(value, bound=True)
            + "\n"
        )
        self.assertTrue(self.parse(body).stages[0].tasks[0].settled)
        self.assertFalse(
            self.parse(body.replace("[-] A", "[-] B")).stages[0].tasks[0].settled
        )

    def test_malformed_or_duplicate_bases_and_blank_fields_cannot_settle(self):
        doc = self.parse("# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n")
        basis = f"[task-sha256:{doc.stages[0].tasks[0].identity}]"
        stale = f"[task-sha256:{'0' * 64}]"
        for text in (
            f"owner — reason {stale} {basis}",
            f"owner — reason {basis} {basis}",
            f"owner [task-sha256:bad] — reason {basis}",
            f"   — reason {basis}",
            f"owner —    {basis}",
        ):
            with self.subTest(text=text):
                body = doc.text + f"    - Resolution: human-cancelled: {text}\n"
                task = self.parse(body).stages[0].tasks[0]
                self.assertFalse(task.settled)
                self.assertTrue(task.resolution_error)
                with self.assertRaisesRegex(LbError, "INVALID_RESOLUTION"):
                    project_document(body.encode(), doc.path, doc.root)

    def test_writers_preserve_field_boundaries_or_refuse_ambiguous_text(self):
        doc = self.parse("# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n")
        task = doc.stages[0].tasks[0]
        for decision, note in (
            ("owner — lead", "reason"),
            ("owner —", "reason"),
            ("owner", "reason [task-sha256:bad]"),
        ):
            with (
                self.subTest(decision=decision, note=note),
                patch("logbook_cli.records.put") as put,
            ):
                with self.assertRaisesRegex(LbError, "Resolution"):
                    resolve_task(doc, task, "not-applicable", decision, note)
                put.assert_not_called()
        changed = resolve_task(doc, task, "not-applicable", "owner", "reason — detail")
        record = self.parse(changed).stages[0].tasks[0].resolution
        self.assertEqual(
            (record["decision"], record["note"]), ("owner", "reason — detail")
        )

    def test_cancel_rejects_ambiguous_decision_before_saving(self):
        from logbook_cli.services.task_lifecycle import semantic_transition

        doc = self.parse("# Work\n## Stage 1\n- [ ] A\n    <!-- lb-task stable -->\n")
        with (
            patch("logbook_cli.services.task_lifecycle.writable", return_value=doc),
            patch("logbook_cli.services.task_lifecycle.save") as save,
            self.assertRaisesRegex(LbError, "Resolution"),
        ):
            semantic_transition(
                "/example", "work.md", "stable", "cancel", "owner — lead", None, False
            )
        save.assert_not_called()

    def test_migration_validates_and_preserves_unified_annotations(self):
        from logbook_cli.task_records import migrate_inline

        doc = self.parse("# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n")
        text = resolve_task(
            doc, doc.stages[0].tasks[0], "human-cancelled", "owner", "reason"
        )
        text += "- [!] B\n    <!-- lb-task paused -->\n    - Resume: pending\n"
        mappings = []
        with patch("logbook_cli.records.put") as put:
            self.assertEqual(migrate_inline(self.parse(text), mappings), text)
            self.assertEqual(mappings, [])
            with self.assertRaisesRegex(LbError, "INVALID_RESOLUTION"):
                migrate_inline(self.parse(text.replace("[-] A", "[-] C")), mappings)
            with self.assertRaisesRegex(LbError, "Resume"):
                migrate_inline(self.parse(text.replace("pending", "unknown")), mappings)
            put.assert_not_called()

    def test_unbound_old_readable_resolution_never_infers_original_text(self):
        task = (
            self.parse(
                "# Work\n## Stage 1\n- [-] A\n    - Resolution: human-cancelled: owner — reason\n"
            )
            .stages[0]
            .tasks[0]
        )
        self.assertFalse(task.settled)
        self.assertTrue(task.resolution_error)

    def test_cancel_writer_and_fresh_decision_after_edit(self):
        from logbook_cli.services.task_lifecycle import semantic_transition

        doc = self.parse("# Work\n## Stage 1\n- [ ] A\n    <!-- lb-task stable -->\n")
        with (
            patch("logbook_cli.services.task_lifecycle.writable", return_value=doc),
            patch(
                "logbook_cli.services.task_lifecycle.save",
                side_effect=lambda doc, changed, *args, **kwargs: changed,
            ),
        ):
            changed = semantic_transition(
                "/example", "work.md", "stable", "cancel", "owner", None, False
            )
        self.assertTrue(self.parse(changed).stages[0].tasks[0].settled)
        stale = changed.replace("[-] A", "[-] B")
        self.assertFalse(self.parse(stale).stages[0].tasks[0].settled)
        historical = stale.replace("Resolution:", "Historical disposition:")
        current = self.parse(historical)
        fresh = resolve_task(
            current,
            current.stages[0].tasks[0],
            "not-applicable",
            "new decision",
            "new reason",
        )
        self.assertIn("Historical disposition:", fresh)
        self.assertEqual(fresh.count("<!-- lb-task stable -->"), 1)
        self.assertTrue(self.parse(fresh).stages[0].tasks[0].settled)

    @patch(
        "logbook_cli.execution.view", return_value={"reply_prefix": None, "state": None}
    )
    def test_invalid_resolution_is_readable_but_write_guards_stay_strict(
        self, execution_view
    ):
        from logbook_cli.document import check, context
        from logbook_cli.task_identity import snapshot
        from logbook_cli.views import state_snapshot

        doc = self.parse("# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n")
        changed = resolve_task(
            doc, doc.stages[0].tasks[0], "human-cancelled", "owner", "reason"
        )
        stale = self.parse(changed.replace("[-] A", "[-] B"))
        before = stale.data
        self.assertEqual(state_snapshot(stale)["overall"]["done"], 0)
        task = context(stale, no_link_content=True)["stages"][0]["tasks"][0]
        self.assertEqual(task["text"], "B")
        self.assertIsNone(task["resolution"])
        self.assertIn(
            "INVALID_RESOLUTION",
            [issue["code"] for issue in check(stale, no_link_content=True)],
        )
        with self.assertRaises(LbError):
            snapshot(stale.stages[0].tasks[0], {"id": "stable"}, stale)
        self.assertEqual(stale.data, before)

    def test_verified_retained_legacy_basis_and_conflicts(self):
        doc = self.parse("# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n")
        value = dict(
            task=doc.stages[0].tasks[0].identity,
            **{"as": "human-cancelled"},
            decision="owner",
            note="reason",
        )
        body = doc.text + "    - Resolution: " + resolution_text(value) + "\n"
        history = {"task": {"stable": {"resolution": value}}}

        def recovered(text, groups):
            return markdown_document(
                text.encode(), doc.path, doc.root, resolution_records=groups
            )

        self.assertTrue(recovered(body, (history,)).stages[0].tasks[0].settled)
        self.assertEqual(
            project_document(
                body.encode(), doc.path, doc.root, resolution_records=(history,)
            )["tasks"]["stable"]["effective_state"],
            "cancelled",
        )
        self.assertFalse(
            recovered(body.replace("[-] A", "[-] B"), (history,))
            .stages[0]
            .tasks[0]
            .settled
        )
        conflict = {"task": {"stable": {"resolution": value | {"note": "different"}}}}
        self.assertFalse(
            recovered(body, (history, conflict)).stages[0].tasks[0].settled
        )
        self.assertFalse(recovered(body, ()).stages[0].tasks[0].settled)

    def test_retained_cancellation_requires_consistent_identity_and_attribution(self):
        doc = self.parse("# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n")
        value = {
            "task": doc.stages[0].tasks[0].identity,
            "as": "cancelled",
            "decision": "owner",
            "note": "reason",
            "actor": "captain",
            "source": "approval",
        }
        data = (
            doc.text + "    - Resolution: " + resolution_text(value) + "\n"
        ).encode()
        row = {"id": "stable", "resolution": value}

        def group(record):
            return {"task": {"stable": record}}

        def read(groups):
            return (
                markdown_document(data, doc.path, doc.root, resolution_records=groups)
                .stages[0]
                .tasks[0]
            )

        good = group(row)
        self.assertTrue(read((good, group({"resolution": value}))).settled)
        for groups in (
            (group(row | {"id": "other"}),),
            (good, group(row | {"id": None})),
            (good, group({"resolution": value | {"actor": "other"}})),
            (good, group({"resolution": value | {"source": "other"}})),
            (group({"resolution": value | {"source": "two\nlines"}}),),
            (good, group(None)),
            (good, group([])),
            (good, group({"resolution": None})),
            (good, {"task": None}),
            (good, None),
        ):
            with self.subTest(groups=groups):
                task = read(groups)
                self.assertFalse(task.settled)
                self.assertTrue(task.resolution_error)
                with self.assertRaisesRegex(LbError, "INVALID_RESOLUTION"):
                    project_document(
                        data, doc.path, doc.root, resolution_records=groups
                    )

    def test_matching_digest_cannot_authorize_execution_with_invalid_resolution(self):
        import tempfile

        from logbook_cli.repository import read_document, require_synced, source_digest

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / "work.md"
            path.write_text(
                "# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n"
                "    - Resolution: human-cancelled: owner — reason\n"
            )
            projection = {
                "source_digest": source_digest(path.read_bytes()),
                "tasks": {"stable": {"effective_state": "cancelled"}},
            }
            run = {
                "identity": {"log_path": path.name, "run_id": "example"},
                "documents": {path.name: projection},
            }
            with patch(
                "logbook_cli.unified.locate", return_value=(root / "run.json", run)
            ):
                doc = read_document(root, path)
                self.assertEqual(doc.sync_status, "stale")
                self.assertFalse(doc.stages[0].tasks[0].settled)
                with self.assertRaisesRegex(LbError, "sync_required"):
                    require_synced(root, path, "stable")
                resolution = {
                    "task": doc.stages[0].tasks[0].identity,
                    "as": "human-cancelled",
                    "decision": "owner",
                    "note": "reason",
                }
                projection["legacy_metadata"] = {
                    "task": {"stable": {"resolution": resolution}}
                }
                recovered, task = require_synced(root, path, "stable")
                self.assertTrue(task.settled)
                self.assertEqual(recovered.sync_status, "synced")

    def test_instance_status_recognizes_a_verified_legacy_disposition(self):
        import tempfile

        from logbook_cli.repository import source_digest
        from logbook_cli.services import instance_status as status

        doc = self.parse(
            "# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n"
            "    - Resolution: human-cancelled: owner — reason\n"
        )
        decision = {
            "task": doc.stages[0].tasks[0].identity,
            "as": "human-cancelled",
            "decision": "owner",
            "note": "reason",
        }
        keys = ["work.md", "prompts/work.md", "thinking/work.md"]
        run = {
            "identity": {"run_id": "example", "log_path": keys[0], "document_paths": keys},
            "documents": {key: {"source_digest": source_digest(doc.data)} for key in keys},
            "legacy_history": {
                key: {"task": {"stable": {"resolution": decision}}} for key in keys
            },
        }
        with (
            tempfile.TemporaryDirectory() as root,
            patch.object(status.startup, "fingerprint", return_value=(True, doc.data)),
            patch.object(status.startup, "instance_owner", return_value=(
                tuple(Path(root).resolve() / key for key in keys[1:]), True, None,
            )),
            patch.object(status.execution, "find_legacy", return_value=(None, None)),
            patch.object(status.unified, "locate", return_value=(None, run)),
            patch.object(status.pairs, "instance_preview", return_value={
                "selection": {}, "provenance": {"inputs": {}}, "startup_prompt": doc.text,
            }),
        ):
            def sync():
                return status.instance_status(
                    root, "work.md", name="example", input_file="input.json"
                )["sync"]

            self.assertEqual(sync(), dict(main="synced", prompt="synced", thinking="synced"))
            del run["legacy_history"][keys[2]]
            self.assertEqual(sync(), dict(main="synced", prompt="synced", thinking="stale"))
            decision["task"] = "0" * 64
            self.assertEqual(sync(), dict(main="stale", prompt="stale", thinking="stale"))

    def test_legacy_sidecar_and_json_original_basis_remain_valid(self):
        import json

        from logbook_cli.document import parse_text
        from logbook_cli.task_records import hydrate

        doc = self.parse("# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n")
        value = dict(
            task=doc.stages[0].tasks[0].identity,
            **{"as": "human-cancelled"},
            decision="owner",
            note="reason",
        )
        legacy = parse_text(
            (doc.text + "    - Resolution: " + resolution_text(value) + "\n").encode(),
            doc.path,
            doc.root,
        )
        legacy.metadata = {"task": {"stable": {"id": "stable", "resolution": value}}}
        hydrate(legacy)
        self.assertTrue(legacy.stages[0].tasks[0].settled)
        inline = doc.text + "    - Resolution: " + json.dumps(value) + "\n"
        self.assertTrue(self.parse(inline).stages[0].tasks[0].settled)
        self.assertFalse(
            self.parse(inline.replace("[-] A", "[-] B")).stages[0].tasks[0].settled
        )

    def test_refused_sync_preserves_markdown_projection_and_history(self):
        import copy
        import tempfile
        from contextlib import nullcontext

        from logbook_cli.repository import source_digest, sync_document

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / "work.md"
            original = self.parse(
                "# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n"
            )
            changed = resolve_task(
                original,
                original.stages[0].tasks[0],
                "not-applicable",
                "owner",
                "reason",
            )
            projection = project_document(changed.encode(), path, root)
            stale = changed.replace("[-] A", "[-] B").encode()
            path.write_bytes(stale)
            run = {
                "identity": {"log_path": "work.md"},
                "documents": {"work.md": projection},
                "legacy_history": {
                    "work.md": {
                        "task": {"stable": {"history": [{"basis": "prior decision"}]}}
                    }
                },
            }
            before = copy.deepcopy(run)
            with (
                patch("logbook_cli.unified.writer", return_value=nullcontext()),
                patch(
                    "logbook_cli.unified.locate", return_value=(root / "run.json", run)
                ),
                patch("logbook_cli.unified.publish_run") as publish,
            ):
                with self.assertRaisesRegex(LbError, "INVALID_RESOLUTION"):
                    sync_document(root, "work.md")
            publish.assert_not_called()
            self.assertEqual(path.read_bytes(), stale)
            self.assertEqual(run, before)
            self.assertNotEqual(projection["source_digest"], source_digest(stale))

    def test_read_only_does_not_relax_resume_or_legacy_validation(self):
        from logbook_cli.document import parse_text
        from logbook_cli.task_identity import snapshot

        body = "# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n    - Resolution: human-cancelled: owner — reason\n"
        current = self.parse(body)
        legacy = parse_text(body.encode(), current.path, current.root)
        with self.assertRaises(LbError):
            snapshot(
                legacy.stages[0].tasks[0], {"id": "stable"}, legacy, read_only=True
            )
        with self.assertRaisesRegex(LbError, "Resume"):
            snapshot(
                current.stages[0].tasks[0],
                {"id": "stable", "resume": "active"},
                current,
                read_only=True,
            )

    def test_unrelated_candidate_edit_keeps_both_retained_basis_sources(self):
        from logbook_cli.document import parse_text
        from logbook_cli.edit import require_valid_candidate

        initial = self.parse(
            "# Work\n## Stage 1\n- [-] A\n    <!-- lb-task stable -->\n"
        )
        value = dict(
            task=initial.stages[0].tasks[0].identity,
            **{"as": "human-cancelled"},
            decision="owner",
            note="reason",
        )
        body = initial.text + "    - Resolution: " + resolution_text(value) + "\n"
        history = {"task": {"stable": {"resolution": value}}}
        for field in ("legacy_history", "legacy_metadata"):
            source = markdown_document(
                body.encode(), initial.path, initial.root, resolution_records=(history,)
            )
            setattr(source, field, history)
            candidate = parse_text(
                (body + "\nMore notes\n").encode(),
                source.path,
                source.root,
                source=source,
            )
            self.assertTrue(candidate.stages[0].tasks[0].settled)
            require_valid_candidate(source, candidate.text)
            stale = parse_text(
                candidate.data.replace(b"[-] A", b"[-] B"),
                source.path,
                source.root,
                source=source,
            )
            self.assertFalse(stale.stages[0].tasks[0].settled)
            with self.assertRaises(LbError):
                require_valid_candidate(source, stale.text)

    def test_legacy_hydration_skips_binding_without_usable_basis_and_readable_line(
        self,
    ):
        from logbook_cli.task_records import hydrate_readable

        doc = self.parse(
            "# Work\n## Stage 1\n- [ ] A\n    <!-- lb-task duplicate -->\n- [ ] B\n    <!-- lb-task duplicate -->\n"
        )
        with patch(
            "logbook_cli.task_identity.bindings",
            side_effect=AssertionError("unexpected identity scan"),
        ):
            hydrate_readable(doc, ({}, {}))
            hydrate_readable(doc, ({"task": {"old": {"history": []}}},))
            hydrate_readable(
                doc, ({"task": {"old": {"resolution": {"task": "0" * 64}}}},)
            )
            bare = self.parse(
                "# Work\n## Stage 1\n- [-] A\n    - Resolution: human-cancelled: owner — reason\n"
            )
            hydrate_readable(bare, ({}, {}))

    def test_normal_document_retains_broken_identity_diagnostics(self):
        from logbook_cli.document import check, context

        body = b"# Work\n## Stage 1\n- [ ] A\n    <!-- lb-task duplicate -->\n- [ ] B\n    <!-- lb-task duplicate -->\n"
        doc = markdown_document(
            body,
            Path("/example/work.md"),
            Path("/example"),
            resolution_records=({}, {}),
        )
        self.assertTrue(context(doc, no_link_content=True)["task_identity_errors"])
        self.assertTrue(check(doc, no_link_content=True))
        with self.assertRaises(LbError):
            project_document(body, doc.path, doc.root, resolution_records=({}, {}))
