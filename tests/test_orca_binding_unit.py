import os
import unittest
from unittest.mock import patch

from logbook_cli.adapters import orca
from logbook_cli.document import LbError
from logbook_cli.services import task_coordination


class OrcaBindingTest(unittest.TestCase):
    session = "orca_session_id:sample"
    directory = "/example/worktree"

    def setUp(self):
        self.worktree = dict(id="worktree", instanceId="instance", hostId="local",
                             path=self.directory, kind="folder")
        self.place = dict(orcaSessionId="sample", kind="terminal", hostId="local",
                          paneKey="tab:leaf", worktreeId="worktree")
        self.terminal = dict(worktreeId="worktree", tabId="tab", leafId="leaf",
                             worktreePath=self.directory, executionHostId="local",
                             verdict="live", connected=True, writable=True,
                             orphaned=False, handle="term_example")

    def metadata(self, executable, *args):
        self.assertEqual(executable, "orca")
        if args == ("worktree", "list"):
            return "runtime", {"truncated": False, "worktrees": [self.worktree]}
        if args == ("agent", "show", self.session):
            return "runtime", dict(orcaSessionId="sample", kind=self.place["kind"],
                                   places=[self.place])
        self.assertEqual(args, ("terminal", "list"))
        return "runtime", {"truncated": False, "terminals": [self.terminal]}

    def locate(self):
        return orca.locate("orca", self.session, "worktree", self.directory)

    def test_configured_executable_is_one_absolute_argument(self):
        executable = "/Example Application/bin/orca"
        with patch.dict(os.environ, {"ORCA_CLI_COMMAND": executable}):
            self.assertEqual(orca.configured_executable(), executable)
        with patch.dict(os.environ, {"ORCA_CLI_COMMAND": "orca --some-flag"}):
            with self.assertRaisesRegex(LbError, "absolute executable"):
                orca.configured_executable()

    def test_folder_to_git_revalidates_explicit_instance_and_address(self):
        with patch.dict(os.environ), patch.object(orca, "request", side_effect=self.metadata):
            os.environ.pop("ORCA_CLI_COMMAND", None)
            binding = self.locate()
            self.worktree["kind"] = "git"
            self.assertEqual(orca.inspect(binding), binding)
            self.worktree["instanceId"] = "replacement"
            with self.assertRaisesRegex(LbError, "differs"):
                orca.inspect(binding)

    def test_changed_terminal_handle_refuses_existing_binding(self):
        with patch.dict(os.environ), patch.object(orca, "request", side_effect=self.metadata):
            os.environ.pop("ORCA_CLI_COMMAND", None)
            binding = self.locate()
            self.terminal["handle"] = "term_replacement"
            with self.assertRaisesRegex(LbError, "differs"):
                orca.inspect(binding)

    def test_chat_uses_native_address_without_terminal_lookup(self):
        self.place["kind"] = "chat"
        with patch.object(orca, "request", side_effect=self.metadata) as request:
            binding = self.locate()
        self.assertEqual(request.call_count, 2)
        self.assertEqual(binding["runtime_locator"]["recipient"],
                         {"kind": "chat", "address": self.session})

    def test_ambiguous_placement_refused(self):
        def metadata(executable, *args):
            runtime, response = self.metadata(executable, *args)
            if "places" in response:
                response["places"].append(self.place)
            return runtime, response

        with patch.object(orca, "request", side_effect=metadata):
            with self.assertRaisesRegex(LbError, "ambiguous"):
                self.locate()

    def test_shared_run_rejects_second_current_binding_even_with_other_handle(self):
        with patch.object(orca, "request", side_effect=self.metadata):
            original = self.locate()
            self.terminal["handle"] = "term_new"
            second = self.locate()
        tasks = {"A": {"current_binding_id": "one", "execution_bindings": {"one": original}}}
        with self.assertRaisesRegex(LbError, "already has"):
            task_coordination.require_unique_orca_session(tasks, "B", second)
        task_coordination.require_unique_orca_session(tasks, "A", second)

    def test_herdr_transport_refuses_orca_before_invoking_native(self):
        with patch.object(orca, "request", side_effect=self.metadata):
            binding = self.locate()
        with self.assertRaisesRegex(LbError, "requires a Herdr binding"):
            task_coordination.native_binding(binding)
