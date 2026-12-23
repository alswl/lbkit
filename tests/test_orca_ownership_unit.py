import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from logbook_cli.document import LbError
from logbook_cli.services import orca_ownership


class OrcaOwnershipTest(unittest.TestCase):
    def test_same_session_has_one_owner_across_runs(self):
        binding = {
            "adapter": "orca",
            "session_id": "orca_session_id:seat",
            "runtime_locator": {"environment": "local"},
        }
        a = {"identity": {"run_id": "first"}, "execution": {"tasks": {}}}
        b = {"identity": {"run_id": "second"}, "execution": {"tasks": {}}}
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            first = SimpleNamespace(root=base, path=base / "first.md")
            second = SimpleNamespace(root=base, path=base / "second.md")
            with (
                patch.object(orca_ownership.captain_handoff, "authority", return_value=base),
                patch.object(orca_ownership.unified, "locate", return_value=(None, a)),
            ):
                with orca_ownership.reserve(first, a, "A", binding, dry_run=True):
                    self.assertEqual(list(base.iterdir()), [])
                with orca_ownership.reserve(first, a, "A", binding, dry_run=False):
                    a["execution"]["tasks"]["A"] = {
                        "current_binding_id": "original",
                        "execution_bindings": {"original": binding},
                    }
                with self.assertRaisesRegex(LbError, "belongs to another"):
                    with orca_ownership.reserve(second, b, "B", binding, dry_run=False):
                        self.fail("second owner admitted")
                a["execution"]["tasks"]["A"]["current_binding_id"] = None
                with orca_ownership.reserve(second, b, "B", binding, dry_run=False):
                    pass

    def test_unverifiable_previous_run_fails_closed(self):
        owner = dict(root="/example", log="/example/log.md", run_id="old", task_id="A")
        with patch.object(
            orca_ownership.unified, "locate", return_value=(None, {"identity": {"run_id": "new"}})
        ):
            with self.assertRaisesRegex(LbError, "previous Run identity"):
                orca_ownership.check_previous(owner, {"task_id": "B"}, {})
