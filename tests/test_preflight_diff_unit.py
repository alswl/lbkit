import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from logbook_cli import task_identity
from logbook_cli.document import parse_text
from logbook_cli.services import preflight_diff, preflight_plan, readiness


class DiffTests(unittest.TestCase):
    def test_shared_and_specific_input(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            doc = parse_text(
                b"# Example\n## Stage 01 Delivery\n- [ ] Verify @example\n",
                root / "test.md",
                root,
            )
            task = doc.stages[0].tasks[0]
            row = dict(
                task_id="A",
                status="ready",
                criteria_digest=task_identity.criteria(task),
                skills=[],
                source="reported design",
                route_ref="route",
            )
            for key in ["common", "build"]:
                (root / key).write_bytes(b"ok")
            current = hashlib.sha256(b"ok").hexdigest()
            common = row | {"inputs": {"common": current}}
            dispatch = row | {"inputs": {"build": current}, "action": "dispatch"}
            evidence = {"observations": [common, dispatch, row | {"task_id": "B"}]}
            for action, count in [("dispatch", 2), ("takeover", 1)]:
                history, active = preflight_plan.observation_index(
                    evidence, "A", action
                )
                self.assertEqual(len(active), count)
                self.assertEqual(history[0]["source"], "reported design")
            (root / "build").write_bytes(b"changed")
            self.assertEqual(
                readiness.evidence_status(doc, task, common, None)[0], "reusable"
            )
            self.assertEqual(
                readiness.evidence_status(doc, task, dispatch, None),
                ("stale", "input_changed"),
            )
            (root / "common").unlink()
            self.assertEqual(
                readiness.evidence_status(doc, task, common, None)[0], "unverified"
            )

    def test_stale_actor_or_candidate(self):
        route = {"route_ref": "r", "task_scopes": {"A": "scope"}}
        row = {
            "source": "report",
            "route_ref": "r",
            "actor": "user",
            "candidate_ref": "old",
        }
        for actor, reason in [
            ("other", "actor_changed"),
            ("user", "candidate_changed"),
        ]:
            result = preflight_diff.classify(
                None, None, "A", actor, route, {"candidate_ref": "new"}, row, None
            )
            self.assertEqual(result, ("stale", reason))

    def test_retained_source_is_not_an_active_check(self):
        old = {"task_id": "A", "id": "old", "source": "external"}
        revised = old | {"id": "new", "supersedes": "old"}
        history, active = preflight_plan.observation_index(
            {"observations": [old, revised]}, "A", "dispatch"
        )
        self.assertEqual(history, [old, revised])
        self.assertEqual(active, [revised])

    def test_unselected_subject_is_not_a_check_request(self):
        self.assertEqual(
            preflight_plan.recorded_check(
                None, None, "A", {}, {"subject_id": None}, None
            )[0],
            "unverified",
        )
