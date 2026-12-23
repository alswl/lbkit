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


    def test_auto_selection_requires_one_native_process_in_ancestry(self):
        shell = SimpleNamespace(pid=12, comm=b"zsh", name=b"zsh")
        agent = SimpleNamespace(pid=9, comm=b"codex", name=b"codex")
        with patch.object(orca_peer, "ancestry", return_value=iter([shell, agent])):
            self.assertEqual(orca_peer.auto_anchor("codex"), 9)
        with patch.object(orca_peer, "ancestry", return_value=iter([shell])):
            with self.assertRaisesRegex(LbError, "unavailable"):
                orca_peer.auto_anchor("codex")

    def test_ttyless_command_can_use_the_same_persistent_ancestor(self):
        agent = SimpleNamespace(pid=9, uid=501, tty=7, seconds=2, microseconds=3)
        with (
            patch.object(orca_peer, "ancestry", return_value=iter([agent])),
            patch.object(orca_peer, "read_process", return_value=agent),
            patch.object(orca_peer.os, "getsid", return_value=8),
            patch.object(orca_peer.os, "getpid", return_value=12),
            patch.object(orca_peer.os, "getcwd", return_value="/workspace"),
            patch.dict(orca_peer.os.environ, {}, clear=True),
        ):
            self.assertEqual(orca_peer.anchor(9, self.binding), {
                "pid": 9, "session": 8, "uid": 501, "tty": 7, "birth": [2, 3],
            })


    def test_auto_selection_never_reads_system_parent_after_native_match(self):
        caller = SimpleNamespace(pid=12, parent=9, uid=501, seconds=2, microseconds=0)
        native = SimpleNamespace(pid=9, parent=3, uid=501, seconds=1, microseconds=0,
                                 comm=b"codex", name=b"codex")

        def process(pid):
            if pid == caller.pid:
                return caller
            if pid == native.pid:
                return native
            raise LbError("system ancestor is unreadable", 4)

        with (
            patch.object(orca_peer, "read_process", side_effect=process) as lookup,
            patch.object(orca_peer.os, "getpid", return_value=12),
            patch.object(orca_peer.os, "geteuid", return_value=501),
        ):
            self.assertEqual(orca_peer.auto_anchor("codex"), 9)
            self.assertEqual([call.args[0] for call in lookup.call_args_list], [12, 9])
