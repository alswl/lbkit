import unittest
from types import SimpleNamespace
from unittest.mock import patch

from logbook_cli.document import LbError
from logbook_cli.services import orca_peer


class OrcaPeerTest(unittest.TestCase):
    binding = {
        "session_id": "orca_session_id:one",
        "runtime_locator": {"recipient": {"kind": "terminal", "address": "term_one"}},
        "work_context": {"working_directory": "/workspace"},
    }

    def test_pid_reuse_cannot_reuse_saved_anchor(self):
        old = {"pid": 40, "session": 20, "uid": 501, "tty": 6, "birth": [1, 100]}
        with patch.object(orca_peer, "anchor", return_value=old | {"birth": [1, 101]}):
            with self.assertRaisesRegex(LbError, "changed"):
                orca_peer.require_anchor(old, self.binding)

    def test_ambient_handle_does_not_establish_process_ancestry(self):
        caller = SimpleNamespace(pid=41, parent=1, uid=501, tty=6, seconds=2, microseconds=0)
        other = SimpleNamespace(pid=40, parent=1, uid=501, tty=6, seconds=1, microseconds=0)
        with (
            patch.object(orca_peer.os, "getpid", return_value=41),
            patch.object(orca_peer.os, "getsid", return_value=20),
            patch.object(orca_peer.os, "geteuid", return_value=501),
            patch.dict(orca_peer.os.environ, {"ORCA_TERMINAL_HANDLE": "term_one"}),
            patch.object(orca_peer, "read_process", side_effect=[caller, other]),
        ):
            with self.assertRaisesRegex(LbError, "outside caller ancestry"):
                orca_peer.anchor(40, self.binding)
