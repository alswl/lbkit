import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from herdr_fixtures import target

from logbook_cli import observation, unified, wait_state
from logbook_cli.document import LbError


def event_record(binding, kind, event_id):
    return {
        "id": "run:" + event_id,
        "observation": {
            "event_id": event_id,
            "kind": kind,
            "state": "unknown" if kind == "unavailable" else kind,
            "binding": binding,
        },
        "handling": "pending" if kind == "unavailable" else "resolved",
        "history": [],
    }


def monitoring_state(*, targets=(), cursors=(), retired=None, events=(), revision=1):
    return {
        "format": "lb-observation",
        "id": "a" * 32,
        "revision": revision,
        "targets": list(targets),
        "cursors": list(cursors),
        "retired": {} if retired is None else retired,
        "events": list(events),
        "answers": [],
    }


class MonitoringTests(unittest.TestCase):
    def test_terminal_evidence_survives_unavailable_cursor_and_blocks_rearm(self):
        unavailable = {
            "state": "unknown",
            "armed": False,
            "sequence": 2,
            "reported": "unavailable",
            "observed": True,
        }
        cases = (
            (
                "exited baseline before first Event",
                target(state="exited"),
                unavailable,
                ("unavailable",),
            ),
            (
                "reported exit before unavailable",
                target(state="working"),
                unavailable,
                ("exited", "unavailable"),
            ),
            (
                "reported identity change before unavailable",
                target(state="working"),
                unavailable,
                ("identity_changed", "unavailable"),
            ),
            (
                "current exited cursor",
                target(state="working"),
                {"state": "exited", "armed": False, "reported": "exited"},
                (),
            ),
            (
                "current identity-changed cursor",
                target(state="working"),
                {"state": "idle", "armed": False, "reported": "identity_changed"},
                (),
            ),
        )
        path = Path("/repo/lb/work.json")
        doc = SimpleNamespace(metadata={"document": {"identity": {"uuid": "a" * 32}}})
        for label, saved, changes, kinds in cases:
            cursor = wait_state.initial(saved) | changes
            if label == "exited baseline before first Event":
                self.assertEqual(cursor["state"], "unknown")
                self.assertEqual(saved["baseline"]["state"], "exited")
            terminal_events = [
                event_record(saved["binding"], kind, f"{kind}-1") for kind in kinds
            ]
            key = hashlib.sha256(observation.encode(saved["binding"])).hexdigest()
            for active_other in (False, True):
                other = target(number=2, state="idle") if active_other else None
                for explicit_baseline in (False, True):
                    readd = {"binding": saved["binding"]}
                    if explicit_baseline:
                        readd["baseline"] = saved["baseline"]
                    targets = [readd] if other is None else [other, readd]
                    contexts = [wait_state.initial(item) for item in targets]
                    for dry_run in (True, False):
                        with self.subTest(
                            evidence=label,
                            active_other=active_other,
                            explicit_baseline=explicit_baseline,
                            dry_run=dry_run,
                        ):
                            current = monitoring_state(
                                targets=() if other is None else [other],
                                cursors=() if other is None else [contexts[0]],
                                retired={key: {"target": saved, "context": cursor}},
                                events=terminal_events,
                                revision=7,
                            )
                            before = observation.encode(current)
                            version = observation.version_token(path, before)
                            with (
                                patch.object(
                                    observation,
                                    "_snapshot",
                                    return_value=(current, version, before),
                                ),
                                patch.object(observation, "scope", return_value=path),
                                patch.object(observation, "_publish") as publish,
                                self.assertRaisesRegex(
                                    LbError,
                                    "terminal binding requires a new identity",
                                ),
                            ):
                                observation._configure(
                                    doc, targets, contexts, version, dry_run
                                )
                            self.assertEqual(observation.encode(current), before)
                            self.assertEqual(
                                observation.version_token(
                                    path, observation.encode(current)
                                ),
                                version,
                            )
                            publish.assert_not_called()

    def test_nonterminal_retired_bindings_and_new_identity_remain_usable(self):
        cases = (
            ("idle", target(state="idle"), {}),
            ("working", target(state="working"), {}),
            ("idle temporarily unavailable", target(state="idle"), "unavailable"),
            ("working temporarily unavailable", target(state="working"), "unavailable"),
        )
        path = Path("/repo/lb/work.json")
        doc = SimpleNamespace(metadata={"document": {"identity": {"uuid": "a" * 32}}})
        for label, saved, unavailable_kind in cases:
            changes = (
                {"state": "unknown", "armed": False, "reported": unavailable_kind}
                if unavailable_kind
                else {}
            )
            cursor = wait_state.initial(saved) | changes
            key = hashlib.sha256(observation.encode(saved["binding"])).hexdigest()
            events = (
                [event_record(saved["binding"], unavailable_kind, "unavailable-1")]
                if unavailable_kind
                else []
            )
            for explicit_baseline in (False, True):
                readd = {"binding": saved["binding"]}
                if explicit_baseline:
                    readd["baseline"] = saved["baseline"]
                for dry_run in (True, False):
                    with self.subTest(
                        state=label,
                        explicit_baseline=explicit_baseline,
                        dry_run=dry_run,
                    ):
                        current = monitoring_state(
                            retired={key: {"target": saved, "context": cursor}},
                            events=events,
                            revision=5,
                        )
                        before = observation.encode(current)
                        version = observation.version_token(path, before)
                        with (
                            patch.object(
                                observation,
                                "_snapshot",
                                return_value=(current, version, before),
                            ),
                            patch.object(observation, "scope", return_value=path),
                            patch.object(observation, "_publish") as publish,
                        ):
                            result = observation._configure(
                                doc,
                                [readd],
                                [wait_state.initial(readd)],
                                version,
                                dry_run,
                            )
                        self.assertEqual(result["observation"]["targets"], [saved])
                        self.assertEqual(result["observation"]["cursors"], [cursor])
                        if dry_run:
                            publish.assert_not_called()
                        else:
                            publish.assert_called_once()

        saved = target(state="working")
        exited_cursor = wait_state.initial(saved) | {
            "state": "exited",
            "armed": False,
            "reported": "exited",
        }
        key = hashlib.sha256(observation.encode(saved["binding"])).hexdigest()
        new_binding = saved["binding"] | {"session_id": "example-native-new"}
        new_identity = {"binding": new_binding, "baseline": saved["baseline"]}
        for dry_run in (True, False):
            with self.subTest(new_identity=True, dry_run=dry_run):
                current = monitoring_state(
                    retired={key: {"target": saved, "context": exited_cursor}},
                    events=[event_record(saved["binding"], "exited", "old-exit")],
                    revision=5,
                )
                before = observation.encode(current)
                version = observation.version_token(path, before)
                with (
                    patch.object(
                        observation, "_snapshot", return_value=(current, version, before)
                    ),
                    patch.object(observation, "scope", return_value=path),
                    patch.object(observation, "_publish") as publish,
                ):
                    result = observation._configure(
                        doc,
                        [new_identity],
                        [wait_state.initial(new_identity)],
                        version,
                        dry_run,
                    )
                self.assertEqual(result["observation"]["targets"], [new_identity])
                if dry_run:
                    publish.assert_not_called()
                else:
                    publish.assert_called_once()

    def test_removing_unreported_exited_baseline_preserves_terminal_cursor(self):
        saved = target(state="exited")
        cursor = wait_state.initial(saved)
        current = monitoring_state(targets=[saved], cursors=[cursor], revision=1)
        doc = SimpleNamespace(metadata={"document": {"identity": {"uuid": "a" * 32}}})
        path = Path("/repo/lb/work.json")
        before = observation.encode(current)
        version = observation.version_token(path, before)
        with (
            patch.object(observation, "_snapshot", return_value=(current, version, before)),
            patch.object(observation, "scope", return_value=path),
            patch.object(observation, "_publish") as publish,
        ):
            removed = observation._configure(doc, [], [], version, False)
        publish.assert_called_once()
        retired = removed["observation"]["retired"]
        key = hashlib.sha256(observation.encode(saved["binding"])).hexdigest()
        self.assertEqual(retired[key]["context"]["state"], "exited")
        self.assertIsNone(retired[key]["context"]["reported"])

        current = removed["observation"]
        for explicit_baseline in (False, True):
            readd = {"binding": saved["binding"]}
            if explicit_baseline:
                readd["baseline"] = saved["baseline"]
            current_bytes = observation.encode(current)
            current_version = observation.version_token(path, current_bytes)
            with (
                self.subTest(explicit_baseline=explicit_baseline),
                patch.object(
                    observation,
                    "_snapshot",
                    return_value=(current, current_version, current_bytes),
                ),
                patch.object(observation, "scope", return_value=path),
                patch.object(observation, "_publish") as republish,
                self.assertRaisesRegex(
                    LbError, "terminal binding requires a new identity"
                ),
            ):
                observation._configure(
                    doc,
                    [readd],
                    [wait_state.initial(readd)],
                    current_version,
                    False,
                )
            self.assertEqual(observation.encode(current), current_bytes)
            self.assertEqual(
                observation.version_token(path, observation.encode(current)),
                current_version,
            )
            republish.assert_not_called()

    def test_omitted_known_baseline_reuses_the_saved_target_and_cursor(self):
        saved = target(state="working")
        cursor = wait_state.initial(saved) | {
            "sequence": 3,
            "reported": "needs_input",
        }
        current = {
            "format": "lb-observation",
            "id": "a" * 32,
            "revision": 4,
            "targets": [saved],
            "cursors": [cursor],
            "retired": {},
            "events": [],
            "answers": [],
        }
        omitted = {"binding": saved["binding"]}
        added = target(number=2, state="idle")
        targets = [omitted, added]
        contexts = [wait_state.initial(item) for item in targets]
        doc = SimpleNamespace(metadata={"document": {"identity": {"uuid": "a" * 32}}})
        with (
            patch.object(observation, "_snapshot", return_value=(current, "token", observation.encode(current))),
            patch.object(observation, "scope", return_value=Path("/repo/lb/work.json")),
            patch.object(observation, "_publish") as publish,
        ):
            for dry_run in (True, False):
                with self.subTest(dry_run=dry_run):
                    result = observation._configure(
                        doc, targets, contexts, "token", dry_run
                    )
                    self.assertEqual(result["observation"]["targets"], [saved, added])
                    self.assertEqual(
                        result["observation"]["cursors"], [cursor, contexts[1]]
                    )
                    self.assertEqual(result["dry_run"], dry_run)
            self.assertEqual(publish.call_count, 1)

    def test_explicit_known_baseline_reset_and_conflict_are_refused(self):
        saved = target(state="working")
        cursor = wait_state.initial(saved)
        current = {
            "format": "lb-observation",
            "id": "a" * 32,
            "revision": 4,
            "targets": [saved],
            "cursors": [cursor],
            "retired": {},
            "events": [],
            "answers": [],
        }
        doc = SimpleNamespace(metadata={"document": {"identity": {"uuid": "a" * 32}}})
        for baseline in ({}, {"state": "idle", "observed_at": "2026-01-02T00:00:00Z"}):
            with (
                self.subTest(baseline=baseline),
                patch.object(observation, "_snapshot", return_value=(current, "token", observation.encode(current))),
                patch.object(observation, "scope", return_value=Path("/repo/lb/work.json")),
                self.assertRaisesRegex(LbError, "known binding baseline cannot reset"),
            ):
                supplied = {"binding": saved["binding"], "baseline": baseline}
                observation._configure(
                    doc, [supplied], [wait_state.initial(supplied)], "token", True
                )
        matching = {"binding": saved["binding"], "baseline": saved["baseline"]}
        with (
            patch.object(observation, "_snapshot", return_value=(current, "token", observation.encode(current))),
            patch.object(observation, "scope", return_value=Path("/repo/lb/work.json")),
        ):
            result = observation._configure(
                doc, [matching], [wait_state.initial(matching)], "token", True
            )
        self.assertEqual(result["observation"]["targets"], [saved])

    def test_first_empty_configuration_is_complete(self):
        doc = SimpleNamespace(metadata={"document": {"identity": {"uuid": "a" * 32}}})
        with (
            patch.object(observation, "_snapshot", return_value=(None, "token", None)),
            patch.object(observation, "scope", return_value=Path("/repo/lb/work.json")),
        ):
            result = observation._configure(doc, [], [], "token", True)
        value = result["observation"]
        self.assertEqual(value["targets"], [])
        self.assertEqual(value["cursors"], [])
        self.assertEqual(value["retired"], {})
        self.assertEqual(value["revision"], 1)
        observation.validate(value)

    def historical_monitoring(self):
        active = target()
        cursor = wait_state.initial(active) | {
            "sequence": 11,
            "reported": "needs_input",
        }
        return {
            "format": "lb-observation",
            "id": "a" * 32,
            "targets": [active],
            "contexts": [cursor],
            "target_revision": 17,
            "events": [{"id": "event-1", "history": [{"id": "action-1"}]}],
            "answers": [{"id": "answer-1", "event_id": "event-1"}],
            "retired": {"previous": {"target": active, "context": cursor}},
            "listener": {
                "invocation_id": "listener-1",
                "status": "ended",
                "generation": 3,
            },
        }

    def test_legacy_import_renames_only_the_top_level_fields(self):
        old = self.historical_monitoring()
        original = observation.encode(old)
        expected = old.copy()
        expected["cursors"] = expected.pop("contexts")
        expected["revision"] = expected.pop("target_revision")
        self.assertEqual(observation.decode_for_migration(original), expected)
        self.assertEqual(
            observation.decode_for_migration(observation.encode(expected)), expected
        )
        self.assertEqual(observation.encode(old), original)

    def test_migration_refuses_mixed_incomplete_and_invalid_field_pairs(self):
        old = self.historical_monitoring()
        without_contexts = {
            key: value for key, value in old.items() if key != "contexts"
        }
        without_revision = {
            key: value for key, value in old.items() if key != "target_revision"
        }
        cases = (
            (old | {"cursors": old["contexts"]}, "ambiguous observation schema"),
            (
                old | {"revision": old["target_revision"]},
                "ambiguous observation schema",
            ),
            (
                without_contexts | {"cursors": old["contexts"]},
                "ambiguous observation schema",
            ),
            (
                without_revision | {"revision": old["target_revision"]},
                "ambiguous observation schema",
            ),
            (without_contexts, "incomplete legacy observation field pair"),
            (without_revision, "incomplete legacy observation field pair"),
            (old | {"target_revision": True}, "invalid observation revision"),
            (old | {"target_revision": -1}, "invalid observation revision"),
            (old | {"contexts": []}, "invalid observation cursors"),
        )
        for value, message in cases:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, message):
                observation.decode_for_migration(observation.encode(value))
        with self.assertRaisesRegex(ValueError, "duplicate JSON key: target_revision"):
            observation.decode_for_migration(
                b'{"target_revision": 17, "target_revision": 17}'
            )

    def test_unified_reader_rejects_legacy_and_mixed_monitoring_fields(self):
        old = self.historical_monitoring()
        current = observation.decode_for_migration(observation.encode(old))
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "sample.json"
            envelope = {
                "format": unified.FORMAT,
                "identity": {
                    "run_id": "b" * 32,
                    "log_path": "sample.md",
                    "document_paths": ["sample.md"],
                },
                "documents": {},
                "execution": {"tasks": {}, "operations": {}, "facts": []},
                "monitoring": current,
            }
            path.write_bytes(unified.encode(envelope))
            self.assertEqual(unified.read(path)["monitoring"], current)
            mixed = current | {
                "contexts": current["cursors"],
                "target_revision": current["revision"],
            }
            for value in (old, mixed):
                with self.subTest(value=value):
                    path.write_bytes(unified.encode(envelope | {"monitoring": value}))
                    with self.assertRaisesRegex(
                        LbError, "legacy observation fields"
                    ) as caught:
                        unified.read(path)
                    self.assertEqual(caught.exception.code, 4)
