"""Unit checks of bytecode policy at the two checkout launcher entry points."""

import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

from logbook_cli import bootstrap

LAUNCHER = Path(__file__).resolve().parents[1] / "bin/lb"


class CheckoutLauncherTests(unittest.TestCase):
    def test_disables_bytecode_before_accessing_bootstrap(self):
        mock_bootstrap = ModuleType("logbook_cli.bootstrap")

        def bootstrap_attribute(name):
            if name != "activate":
                raise AttributeError(name)
            self.assertTrue(sys.dont_write_bytecode)
            return activate

        activate = Mock()
        mock_bootstrap.__getattr__ = bootstrap_attribute
        mock_cli = ModuleType("logbook_cli.cli")
        mock_cli.main = Mock()
        with (
            patch.object(sys, "dont_write_bytecode", False),
            patch.object(sys, "path", sys.path.copy()),
            patch.dict(sys.modules, {
                "logbook_cli.bootstrap": mock_bootstrap,
                "logbook_cli.cli": mock_cli,
            }),
        ):
            runpy.run_path(str(LAUNCHER))
        activate.assert_called_once_with(str(LAUNCHER))
        mock_cli.main.assert_not_called()

    def test_venv_reexec_disables_bytecode_before_python_startup(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            entry = root / "bin/lb"
            python = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            python.parent.mkdir(parents=True)
            python.touch()
            with (
                patch.object(bootstrap, "__file__", str(root / "src/logbook_cli/bootstrap.py")),
                patch.object(sys, "argv", [str(entry), "stack", "check", "--json"]),
                patch.object(bootstrap.os, "execv", side_effect=SystemExit) as execv,
            ):
                with self.assertRaises(SystemExit):
                    bootstrap.activate(str(entry))
            execv.assert_called_once_with(
                str(python), [str(python), "-B", str(entry), "stack", "check", "--json"]
            )
