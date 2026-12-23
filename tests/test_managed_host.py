import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from click.testing import CliRunner

from logbook_cli.cli import app
from logbook_cli.document import LbError
from logbook_cli.services import managed_host as host
from logbook_cli.services.common import Result


class ManagedHostPathTests(unittest.TestCase):
    def test_client_reaches_broker_without_using_host_guidance_registry(self):
        with (
            patch.object(
                host.captain_handoff, "admission", side_effect=AssertionError
            ) as gate,
            patch.object(
                host, "request_host", return_value={"verified": True}
            ) as request,
        ):
            result = CliRunner().invoke(
                app, ["host", "request"], input='{"action":"identity"}'
            )
            self.assertEqual(result.exit_code, 0, result.output)
            gate.assert_not_called()
            request.assert_called_once_with({"action": "identity"})

    def test_broker_admits_writes_on_host_and_reads_without_a_held_gate(self):
        with patch.object(host.captain_handoff, "admission") as gate:
            with host.request_admission({"action": "identity"}):
                gate.assert_not_called()
            with host.request_admission({"action": "claim"}):
                gate.assert_not_called()
            with host.request_admission({"action": "claim", "signature": "fixture"}):
                gate.assert_called_once_with()

    def test_codex_uses_owner_controlled_system_pem_without_keychain(self):
        env = {}
        with patch.object(
            Path, "lstat", return_value=SimpleNamespace(st_mode=0o100644, st_uid=0)
        ):
            host.configure_codex_trust(env)
        self.assertEqual(env, {"SSL_CERT_FILE": str(host.MACOS_CA_BUNDLE)})
        for key in ("SSL_CERT_FILE", "CODEX_CA_CERTIFICATE"):
            configured = {key: "/example/trusted.pem"}
            with patch.object(Path, "lstat") as lookup:
                host.configure_codex_trust(configured)
            lookup.assert_not_called()
            self.assertEqual(configured, {key: "/example/trusted.pem"})
        with (
            patch.object(
                Path, "lstat", return_value=SimpleNamespace(st_mode=0o100666, st_uid=0)
            ),
            self.assertRaisesRegex(LbError, "root-owned"),
        ):
            host.configure_codex_trust({})

    def test_managed_identity_refuses_session_change(self):
        with (
            patch.object(
                host.run_ownership,
                "caller",
                return_value={
                    "server": "fixture",
                    "pane_id": "w1:p1",
                    "session_id": "before",
                },
            ),
            patch.object(
                host.captain_handoff,
                "live_agent",
                return_value=(
                    {},
                    {"session_id": "after", "agent_id": "example"},
                ),
            ),
            self.assertRaisesRegex(LbError, "changed"),
        ):
            host.managed_identity()

    def test_broker_ownership_preserves_preview_and_signed_admission(self):
        with TemporaryDirectory() as directory:
            doc = SimpleNamespace(root=Path(directory).resolve())
            with (
                patch.object(host, "load", return_value=doc),
                patch.object(host.run_ownership, "change") as change,
            ):
                request = {
                    "action": "transfer",
                    "execution_version": "v",
                    "basis": "fixture",
                }
                host.coordinate(str(doc.root), "log.md", request)
                change.assert_called_once_with(
                    str(doc.root), "log.md", "v", "fixture", None, True, transfer=True
                )
                invalid = request | {"signature": "self-reported approval"}
                with self.assertRaisesRegex(LbError, "detached SSH signature"):
                    host.coordinate(str(doc.root), "log.md", invalid)
                signature = "-----BEGIN SSH SIGNATURE-----\nfixture\n"

                def verify_pass_through(
                    root, log, token, basis, signature_file, dry_run, *, transfer
                ):
                    self.assertTrue(transfer)
                    self.assertFalse(dry_run)
                    self.assertEqual(Path(signature_file).read_text(), signature)
                    return {"version_token": "new"}

                change.side_effect = verify_pass_through
                self.assertEqual(
                    host.coordinate(
                        str(doc.root), "log.md", request | {"signature": signature}
                    ),
                    {"version_token": "new"},
                )
            self.assertEqual(list(doc.root.iterdir()), [])

    def test_trusted_endpoint_is_one_loopback_port(self):
        self.assertIn("localhost:9000", host.proxy_rule("127.0.0.1:9000"))
        for value in ("192.0.2.1:9000", "127.0.0.1:*", "127.0.0.1:65536"):
            with self.subTest(value=value), self.assertRaises(LbError):
                host.proxy_rule(value)

    def test_rejects_control_paths_hidden_scope_and_links(self):
        with TemporaryDirectory() as directory:
            cwd = Path(directory).resolve()
            self.assertEqual(
                host.business_target(cwd, cwd, "src/main.py"), cwd / "src/main.py"
            )
            for path in ("../outside", ".git/config", "LB/run.json", "AGENTS.md"):
                with self.subTest(path=path), self.assertRaises(LbError):
                    host.business_target(cwd, cwd, path)
            hidden = cwd / ".lbkit"
            hidden.mkdir()
            with self.assertRaises(LbError):
                host.business_target(cwd, hidden, "entry")
            (cwd / "link").symlink_to(cwd / "other")
            with self.assertRaisesRegex(LbError, "symbolic links"):
                host.business_target(cwd, cwd, "link")
            nested = cwd / "nested"
            nested.mkdir()
            (nested / ".git").mkdir()
            with self.assertRaisesRegex(LbError, "nested worktree"):
                host.business_target(cwd, cwd, "nested/main.py")

    def test_broker_does_not_proxy_unverified_send_or_launcher_binding(self):
        for action in ("send", "bind"):
            with (
                self.subTest(action=action),
                self.assertRaisesRegex(LbError, "Unsupported"),
            ):
                host.coordinate(".", "unused.md", {"action": action})

    def test_new_seat_pins_binding_only_after_authorized_write(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            control, work = root / "control", root / "work"
            control.mkdir()
            work.mkdir()
            doc = SimpleNamespace(root=control, path=control / "log.md")
            run = {
                "execution": {
                    "tasks": {
                        "T1": {
                            "current_binding_id": "native-binding",
                            "assignment_revision": 3,
                        }
                    }
                }
            }
            request = {"path": "new.py", "expected_sha256": None, "text": "pass\n"}
            with (
                patch.object(host, "load", return_value=doc),
                patch.object(host.unified, "locate", return_value=(None, run)),
                patch.object(host.run_ownership, "caller", return_value={}),
                patch.object(host, "authorize") as authorize,
            ):
                result = host.edit(
                    str(control),
                    str(doc.path),
                    work,
                    work,
                    "T1",
                    1,
                    None,
                    None,
                    request,
                )
            self.assertEqual(authorize.call_count, 2)
            self.assertEqual(authorize.call_args.args[-2:], ("native-binding", 3))
            self.assertEqual(result["binding_id"], "native-binding")
            self.assertEqual(result["assignment_revision"], 3)
            self.assertEqual((work / "new.py").read_text(), "pass\n")


class ManagedHostAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.cwd = Path("/example/business")
        self.doc = SimpleNamespace(root=Path("/control"), path=Path("/control/log.md"))
        self.captain = {"machine_id": "local", "session_id": "captain"}
        self.sailor = {"machine_id": "local", "session_id": "sailor"}
        self.execution = {
            "coordinator_history": [{"term": 1, "coordinator": self.captain}],
            "tasks": {
                "T1": {
                    "current_binding_id": "binding",
                    "assignment_revision": 2,
                    "execution_bindings": {
                        "binding": {"machine": "local", "assignment_revision": 2}
                    },
                }
            },
        }
        self.projection = {
            "takeover": None,
            "release": None,
            "handoff_reported_complete": False,
        }
        self.enterContext(
            patch(
                "logbook_cli.task_identity.bindings",
                return_value={
                    "T1": (
                        SimpleNamespace(
                            repositories=["business"],
                            text="Edit @business",
                            annotations=[],
                        ),
                        None,
                        None,
                    )
                },
            )
        )
        self.enterContext(
            patch(
                "logbook_cli.services.skill_capabilities.approved_execution_directory",
                return_value=(str(self.cwd), str(self.cwd)),
            )
        )
        self.enterContext(
            patch("logbook_cli.services.skill_capabilities.execution_definitions")
        )
        self.enterContext(
            patch.object(
                host.task_authority.execution, "read", return_value=(None, None, {})
            )
        )
        self.enterContext(
            patch.object(
                host.task_authority.execution,
                "projection",
                return_value=self.projection,
            )
        )
        self.grants = self.enterContext(
            patch.object(host.task_authority.policy, "grants_at", return_value=[])
        )
        self.query = self.enterContext(
            patch.object(host.task_authority, "query", return_value=Result({}))
        )

    def authorize(self, identity, term=1, revision=2):
        host.authorize(
            self.doc,
            {"execution": self.execution},
            "T1",
            self.cwd,
            identity,
            term,
            "binding",
            revision,
        )

    def test_native_sailor_does_not_need_new_grant(self):
        self.authorize(self.sailor)
        self.assertEqual(self.query.call_args.args[3:5], ("sailor", "edit"))
        self.grants.assert_not_called()

    def test_stale_term_machine_and_assignment_refused(self):
        with self.assertRaisesRegex(LbError, "current Run term"):
            self.authorize(self.sailor, term=2)
        with self.assertRaisesRegex(LbError, "wrong Run machine"):
            self.authorize(self.sailor | {"machine_id": "other"})
        with self.assertRaisesRegex(LbError, "assignment and binding"):
            self.authorize(self.sailor, revision=1)
        self.query.assert_not_called()

    def test_takeover_hold_expiry_and_handback(self):
        with self.assertRaisesRegex(LbError, "explicit takeover"):
            self.authorize(self.captain)
        self.projection["takeover"] = {"origin": "explicit"}
        with self.assertRaisesRegex(LbError, "current edit grant"):
            self.authorize(self.captain)
        with self.assertRaisesRegex(LbError, "handback"):
            self.authorize(self.sailor)
        self.grants.return_value = [
            {
                "session_id": "captain",
                "operations": ["edit"],
                "repositories": ["business"],
            }
        ]
        self.authorize(self.captain)
        self.grants.return_value = []
        with self.assertRaisesRegex(LbError, "current edit grant"):
            self.authorize(self.captain)
        self.projection.update(
            release={"id": "release"}, handoff_reported_complete=True
        )
        with self.assertRaisesRegex(LbError, "explicit takeover"):
            self.authorize(self.captain)
        self.authorize(self.sailor)
