from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from logbook_cli import execution_facts, local_scope, task_authority
from logbook_cli.document import LbError
from logbook_cli.services import managed_host as host
from logbook_cli.services import task_authority as service


class LocalTakeoverTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.work = base / "orchard"
        self.work.mkdir()
        control = base / "control"
        control.mkdir()
        self.doc = SimpleNamespace(
            root=control,
            path=control / "log.md",
            markdown_authority=True,
            sync_status="synced",
        )
        self.task = SimpleNamespace(
            text="Edit @orchard",
            annotations=[],
            repositories=["orchard"],
            human=False,
            effective_state="active",
        )
        self.scope = dict(
            directory=str(self.work),
            repository="orchard",
            operations=["read", "edit"],
            task_ids=["T1"],
            expires_at="2030-01-01T00:00:00Z",
        )
        self.fact = dict(
            kind="takeover",
            id="t",
            source=dict(kind="human_instruction", ref="order"),
            origin="explicit",
            release_condition=None,
            local_scope=self.scope,
        )
        self.owner = dict(
            kind="ownership",
            id="o",
            takeover_id="t",
            source=dict(kind="runtime_observation", ref="release"),
            owner="c",
            settled=True,
            conflicts=False,
        )
        self.current = dict(captain="c", facts=[self.fact, self.owner], operations=[])
        self.run = {"execution": {"tasks": {"T1": {}}}}
        for obj, key, result in [
            (service, "load", self.doc),
            (host, "load", self.doc),
            (service.unified, "locate", (None, self.run)),
            (service, "bindings", {"T1": (self.task, None, {})}),
            (service, "task_dependencies", []),
            (service, "require_preflight_clear", None),
            (service, "get", {"value": "active"}),
            (service.execution, "read", (None, None, self.current)),
            (service, "guidance_held", False),
            (task_authority, "now", datetime(2029, 1, 1, tzinfo=timezone.utc)),
        ]:
            self.enterContext(patch.object(obj, key, return_value=result))
        self.enterContext(
            patch(
                "logbook_cli.services.skill_capabilities.workdirs",
                return_value=[
                    {"machine_name": "local", "paths": [{"path": str(self.work)}]}
                ],
            )
        )
        for obj in (service, service.run_ownership, service.captain_handoff):
            self.enterContext(
                patch.object(
                    obj, "caller", side_effect=AssertionError("unexpected host query")
                )
            )

        (self.work / ".git").mkdir()
        self.git = self.enterContext(
            patch(
                "logbook_cli.services.skill_capabilities.subprocess.run",
                return_value=SimpleNamespace(stdout=f"{self.work}\n{self.work}/.git\n"),
            )
        )
        with patch(
            "logbook_cli.task_identity.lookup", return_value=(self.task, None, {})
        ):
            local_scope.pin(self.doc, self.scope)

    def test_same_path_different_worktree_or_repository(self):
        self.assertEqual(self.check().code, 0)
        original = self.work.with_name("approved")
        self.work.rename(original)
        self.work.mkdir()
        self.assertEqual(self.check().code, 4)
        (self.work / ".git").mkdir()
        self.assertEqual(self.check().code, 4)
        self.work.rename(self.work.with_name("second"))
        original.rename(self.work)
        (self.work / ".git").rename(self.work / "former")
        (self.work / ".git").mkdir()
        self.assertEqual(self.check().code, 4)

    def test_older_scope_requires_new_enrollment(self):
        self.scope.pop("identity")
        execution_facts.validate_fact(self.fact, [])
        self.assertEqual(self.check().value["decision"]["code"], "LOCAL_SCOPE_REENROLL")

    def check(self, op="edit"):
        return service.query(".", "log.md", "T1", "captain", op, check=True)

    def test_local_scope(self):
        execution_facts.validate_fact(self.fact, [])
        execution_facts.validate_fact(self.owner, [self.fact])
        for op in ("read", "edit"):
            self.assertEqual(
                self.check(op).value["decision"]["basis"], "explicit_local_takeover"
            )
        for changes in (
            dict(task_ids=["T2"]),
            dict(operations=["read"]),
            dict(repository="elsewhere"),
            dict(expires_at="2029-01-01T00:00:00Z"),
        ):
            with patch.dict(self.scope, changes):
                self.assertEqual(self.check().code, 4)
        for changes in (dict(settled=False), dict(conflicts=True)):
            with patch.dict(self.owner, changes):
                self.assertEqual(self.check().code, 4)
        self.current["facts"].append(
            dict(kind="delegation-release", scope="advancement", id="release")
        )
        self.assertEqual(self.check().code, 4)

    def test_revocation_after_read_does_not_publish(self):
        from logbook_cli.task_identity import criteria

        self.assertEqual(self.check().code, 0)
        self.run["execution"]["tasks"]["T1"]["authority"] = [
            {
                "event": event,
                "criteria": criteria(self.task),
                "recorded_at": "2028-01-01T00:00:00Z",
            }
            for event in [
                dict(
                    kind="grant", id="g", repositories=["orchard"], operations=["edit"]
                ),
                dict(kind="revoke", id="r", grant_id="g"),
            ]
        ]
        with self.assertRaises(LbError):
            host.verify_local(self.doc, "T1", self.work, "o")
        self.assertEqual(self.check("read").code, 0)

    def test_malformed_scope(self):
        for changes in (
            dict(directory="../other"),
            dict(operations=["push"]),
            dict(task_ids=[]),
            dict(expires_at="2029-01-01"),
        ):
            with self.assertRaises(LbError):
                execution_facts.validate_fact(
                    self.fact | {"local_scope": self.scope | changes}, []
                )
        with self.assertRaises(LbError):
            execution_facts.validate_fact(self.fact | {"origin": "automatic"}, [])

    def test_edit_rechecks_owner_before_publish(self):
        req = {"path": "new.py", "expected_sha256": None, "text": "pass"}

        def write():
            return host.edit(
                ".",
                "log.md",
                self.work,
                self.work,
                "T1",
                None,
                None,
                None,
                req,
                local_owner="o",
            )

        verify = host.verify_local

        def revoke(*args):
            verify(*args)
            self.owner["id"] = "changed"

        with (
            patch.object(host, "verify_local", side_effect=revoke),
            self.assertRaises(LbError),
        ):
            write()
        self.assertFalse((self.work / "new.py").exists())
        self.owner["id"] = "o"
        self.assertEqual(write()["ownership_id"], "o")
        with self.assertRaises(LbError):
            write()
        self.assertEqual((self.work / "new.py").read_text(), "pass")

    def test_expiry_during_last_git_check(self):
        self.git.reset_mock()

        def slow_git(*args, **kwargs):
            if self.git.call_count == 2:
                task_authority.now.return_value = datetime(
                    2031, 1, 1, tzinfo=timezone.utc
                )
            return self.git.return_value

        self.git.side_effect = slow_git
        with self.assertRaises(LbError):
            host.edit(
                ".",
                "log.md",
                self.work,
                self.work,
                "T1",
                None,
                None,
                None,
                {"path": "late.py", "expected_sha256": None, "text": "late"},
                local_owner="o",
            )
        self.assertEqual(self.git.call_count, 2)
        self.assertFalse((self.work / "late.py").exists())

    def test_file_change_during_final_git_check_is_not_overwritten(self):
        target = self.work / "race.py"
        target.write_bytes(b"")
        self.git.reset_mock()

        def other_writer(*args, **kwargs):
            if self.git.call_count == 2:
                target.write_bytes(b"external")
            return self.git.return_value

        self.git.side_effect = other_writer
        with self.assertRaises(LbError):
            host.edit(
                ".",
                "log.md",
                self.work,
                self.work,
                "T1",
                None,
                None,
                None,
                {
                    "path": "race.py",
                    "expected_sha256": host.hashlib.sha256(b"").hexdigest(),
                    "text": "local",
                },
                local_owner="o",
            )
        self.assertEqual(target.read_bytes(), b"external")

    def test_registered_sibling_worktree(self):
        linked = self.work.with_name("orchard-fix")
        linked.mkdir()
        self.git.return_value = SimpleNamespace(stdout=f"{linked}\n{self.work}/.git\n")
        scope = self.scope | {"directory": str(linked)}
        scope.pop("identity")
        with (
            patch(
                "logbook_cli.services.skill_capabilities.workdirs",
                return_value=[
                    {
                        "machine_name": "local",
                        "paths": [{"path": str(linked)}, {"path": str(self.work)}],
                    }
                ],
            ),
            patch(
                "logbook_cli.task_identity.lookup", return_value=(self.task, None, {})
            ),
        ):
            local_scope.pin(self.doc, scope)
        self.assertEqual(scope["identity"]["worktree"]["inode"], linked.stat().st_ino)
        self.assertEqual(
            scope["identity"]["repository"], self.scope["identity"]["repository"]
        )
