import json
import unittest
from contextlib import ExitStack, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from logbook_cli import configuration, unified
from logbook_cli.adapters import orca
from logbook_cli.document import LbError
from logbook_cli.services import orca_lifecycle


class OrcaLifecycleTest(unittest.TestCase):
    mapping = {
        "agent_id": "codex", "model": "sample-model", "effort": "high", "surface": "terminal",
    }

    def test_config_accepts_optional_explicit_native_mapping_without_version_change(self):
        config = {
            "version": "0.2.0", "settings": {},
            "agents": {"worker": {
                "status": "available", "launcher": {"command": "shell_function", "args": []},
                "model": "original-model", "deployment": "unknown", "suitable_for": [],
            }},
        }
        configuration.validate(config)
        config["agents"]["worker"]["orca"] = self.mapping
        configuration.validate(config)
        self.assertEqual(config["agents"]["worker"]["launcher"]["command"], "shell_function")
        config["agents"]["worker"]["orca"] = self.mapping | {"command": "replacement"}
        with self.assertRaisesRegex(LbError, "mapping requires"):
            configuration.validate(config)

    def test_launch_retries_only_the_native_operation_in_same_context(self):
        envelope = {
            "ok": True, "_meta": {"runtimeId": "host"},
            "result": {
                "operationId": "native-op", "worktreeId": "worktree",
                "outcome": {"kind": "terminal", "handle": "term_one", "paneKey": "tab:pane"},
                "receipt": {"mode": "terminal", "preferred": "terminal", "reason": "explicit",
                            "detail": "requested terminal"},
            },
        }
        process = Mock(returncode=0, stdout=json.dumps(envelope))
        with patch.object(orca.subprocess, "run", return_value=process) as execute:
            receipt = orca.launch(
                "/tools/orca", self.mapping, "id:worktree", "/worktree", "host", "native-op",
                worktree_id="worktree",
            )
        argv = execute.call_args.args[0]
        self.assertEqual(argv, [
            "/tools/orca", "agent", "launch", "--agent", "codex", "--worktree", "id:worktree",
            "--model", "sample-model", "--effort", "high", "--surface", "terminal",
            "--retry-launch", "native-op", "--environment", "local", "--json",
        ])
        self.assertEqual(execute.call_args.kwargs["cwd"], "/worktree")
        self.assertEqual(receipt["native_operation_id"], "native-op")
        self.assertEqual(receipt["status"], "launched")

    def test_lost_launch_only_accepts_recovery_id_from_official_error(self):
        envelope = {
            "ok": False, "_meta": {"runtimeId": "host"},
            "error": {"details": {"operationId": "native-op"}},
        }
        with patch.object(orca.subprocess, "run", return_value=Mock(
            returncode=1, stdout=json.dumps(envelope),
        )):
            self.assertEqual(orca.launch(
                "/tools/orca", self.mapping, "id:worktree", "/worktree", "host",
            ), {"status": "unknown", "native_operation_id": "native-op"})

    def test_surface_fallback_is_not_success_and_retains_the_created_address(self):
        envelope = {
            "ok": True, "_meta": {"runtimeId": "host"},
            "result": {"outcome": {"kind": "terminal", "handle": "term_one"}},
        }
        with patch.object(orca.subprocess, "run", return_value=Mock(
            returncode=0, stdout=json.dumps(envelope),
        )):
            receipt = orca.launch(
                "/tools/orca", self.mapping | {"surface": "chat"}, "id:worktree", "/worktree", "host",
            )
        self.assertEqual(receipt, {
            "status": "surface_mismatch", "kind": "terminal", "address": "term_one",
        })

    def test_ambiguous_workspace_id_refuses_even_if_the_names_differ(self):
        with self.assertRaisesRegex(LbError, "ambiguous"):
            orca.unique(
                [{"id": "same", "name": "one"}, {"id": "same", "name": "two"}],
                lambda row: row["id"] == "same", "worktree",
            )


    def test_launch_intent_precedes_effect_and_unknown_blocks_fresh_start(self):
        root = Path("/example")
        doc = SimpleNamespace(root=root, path=root / "log.md", sync_status="synced")
        run = {"identity": {"run_id": "R"}, "execution": {}}
        with ExitStack() as stack:
            overrides = {
                "configuration.resolve": {
                    "agent_id": "worker", "agent_digest": "digest",
                    "agent": {"status": "available", "orca": self.mapping},
                },
                "services.orca_lifecycle.shutil.which": "/tools/orca",
                "services.orca_lifecycle.launcher_path": "/tools/lb",
                "services.orca_lifecycle.read_document": doc,
                "services.orca_lifecycle.require_preflight_clear": None,
                "services.orca_lifecycle.get": {"value": "active"},
                "services.run_ownership.transport_fence": nullcontext(),
                "services.run_ownership.require_coordinator": None,
                "unified.writer": nullcontext(),
                "unified.locate": (root / "run.json", run),
                "adapters.orca.inventory": ("host", [
                    {"id": "W", "instanceId": "I", "path": "/work"},
                ]),
                "adapters.orca.worktree_selector": "id:W",
                "adapters.orca.request": ("host", {"agents": [{"id": "codex"}]}),
            }
            for name, value in overrides.items():
                stack.enter_context(patch(f"logbook_cli.{name}", return_value=value))
            publish = stack.enter_context(patch.object(unified, "publish_run"))

            def uncertain(*args, **kwargs):
                self.assertEqual(kwargs["worktree_id"], "W")
                self.assertEqual(publish.call_count, 1)
                self.assertEqual(run["execution"]["orca_launches"]["launch"]["status"], "unknown")
                return {"status": "unknown", "native_operation_id": "official"}

            invoke = stack.enter_context(patch.object(orca, "launch", side_effect=uncertain))

            def start(operation, retry):
                return orca_lifecycle.launch(
                    str(root), "log.md", "worker", "W", "/work", operation,
                    unified.section_token(run, "execution"), False, retry,
                )

            start("launch", False)
            with self.assertRaisesRegex(LbError, "unknown"):
                start("launch", False)
            with self.assertRaisesRegex(LbError, "unresolved"):
                start("other", False)
            invoke.assert_called_once()
            invoke.side_effect = None
            invoke.return_value = {"status": "launched", "kind": "terminal", "address": "term_one"}
            start("launch", True)
            self.assertEqual(invoke.call_args.args[-1], "official")
            start("launch", False)
            self.assertEqual(invoke.call_count, 2)


    def test_bootstrap_targets_assigned_log_and_drives_both_challenges(self):
        root = Path("/example/control root")
        prompt = orca_lifecycle.receiver_prompt(
            SimpleNamespace(root=root, path=root / "logs" / "log.md"),
            "/example/worktree", "/Example App/orca", "/tools/lb",
        )
        self.assertIn("lb-orca-ready", prompt)
        self.assertIn("--root '/example/control root'", prompt)
        self.assertIn("claim-context logs/log.md", prompt)
        self.assertIn("claim-prepare logs/log.md", prompt)
        self.assertIn("result-prepare logs/log.md", prompt)
        self.assertIn("do not replace the original message ID", prompt)
        self.assertIn("Do not add --wait", prompt)

    def test_launch_rejects_unverified_bootstrap_without_relaunching(self):
        envelope = {
            "ok": True, "_meta": {"runtimeId": "host"},
            "result": {
                "operationId": "one", "worktreeId": "W",
                "outcome": {"kind": "terminal", "handle": "term_one"},
                "prompt": {"outcome": "handed-to-terminal"},
            },
        }
        with patch.object(orca.subprocess, "run", return_value=Mock(
            returncode=0, stdout=json.dumps(envelope),
        )) as invoke:
            result = orca.launch(
                "/orca", self.mapping, "id:W", "/work", "host",
                worktree_id="W", prompt="bootstrap",
            )
            self.assertEqual(result["status"], "launched")
            self.assertIn("bootstrap", invoke.call_args.args[0])
            envelope["result"]["prompt"]["outcome"] = "unknown"
            invoke.return_value.stdout = json.dumps(envelope)
            result = orca.launch(
                "/orca", self.mapping, "id:W", "/work", "host",
                worktree_id="W", prompt="bootstrap",
            )
        self.assertEqual(result["status"], "bootstrap_unverified")
        self.assertEqual(result["address"], "term_one")
