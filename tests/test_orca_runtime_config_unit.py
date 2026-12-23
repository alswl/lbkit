import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from logbook_cli import configuration
from logbook_cli.adapters import orca
from logbook_cli.document import LbError


class OrcaRuntimeConfigTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = {
            "version": "0.2.0",
            "settings": {"default_agent": "worker", "runtime": {
                "herdr": {"label_prefix": "^"},
                "orca": {"cli_command": "/Example Application/orca"},
            }},
            "agents": {"worker": {
                "status": "available",
                "launcher": {"command": "approved-shell-function", "args": []},
                "model": "default-model", "deployment": "unknown", "suitable_for": [],
                "orca": {"agent_id": "codex", "model": "example-model", "effort": "low",
                         "surface": "terminal"},
            }},
        }
        self.path = self.root / configuration.NAME
        self.path.write_bytes(configuration.encode(self.config))

    def test_dual_config_defaults_to_herdr_with_explicit_orca_selection(self):
        original = self.path.read_bytes()
        effective = configuration.resolve(self.root)
        self.assertEqual(effective["runtime_adapter"], "herdr")
        self.assertEqual(effective["runtime_source"], "default")
        self.assertIsNone(effective["orca_launch_mapping"])
        effective = configuration.resolve(self.root, runtime_adapter="orca")
        self.assertEqual(effective["runtime_adapter"], "orca")
        self.assertEqual(effective["runtime_source"], "--runtime")
        self.assertEqual(effective["orca_launch_mapping"]["effort"], "low")
        self.assertEqual(effective["settings"]["runtime"]["herdr"]["label_prefix"], "^")
        self.assertEqual(self.path.read_bytes(), original)

    def test_config_update_merges_runtime_without_overwriting_herdr(self):
        effective = configuration.resolve(self.root, overrides={
            "settings": {"runtime": {"adapter": "orca"}},
        })
        self.assertEqual(effective["runtime_adapter"], "orca")
        self.assertEqual(effective["settings"]["runtime"]["herdr"], {"label_prefix": "^"})
        self.assertEqual(effective["settings"]["runtime"]["orca"],
                         {"cli_command": "/Example Application/orca"})

    def test_bad_runtime_and_ambiguous_orca_mapping_refuse(self):
        for runtime in (
            {"adapter": "auto"},
            {"orca": {"cli_command": "orca --json"}},
            {"orca": {"cli_command": "/tools/orca", "command": "/other/orca"}},
            {"orca": {"cli_command": "/"}},
            [],
        ):
            with self.subTest(runtime=runtime):
                with self.assertRaises(LbError):
                    configuration.resolve(
                        self.root, overrides={"settings": {"runtime": runtime}},
                    )

    def test_environment_takes_precedence_without_path_changes(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(orca.configured_executable(self.root), "/Example Application/orca")
        with patch.dict(os.environ, {"ORCA_CLI_COMMAND": "/official/orca"}):
            self.assertEqual(orca.configured_executable(self.root), "/official/orca")
        with patch.dict(os.environ, {"ORCA_CLI_COMMAND": "orca"}):
            with self.assertRaisesRegex(LbError, "absolute"):
                orca.configured_executable(self.root)


    def test_runtime_resolve_accepts_the_cli_string_root(self):
        result = configuration.resolve(str(self.root), "worker", runtime_adapter="orca")
        self.assertEqual(result["runtime_adapter"], "orca")
        self.assertEqual(result["orca_launch_mapping"]["agent_id"], "codex")
