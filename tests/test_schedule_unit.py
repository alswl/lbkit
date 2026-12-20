import unittest
from pathlib import Path

from logbook_cli.document import parse_text
from logbook_cli.services import resource_conflicts as resources
from logbook_cli.services import schedule


def scope(key, **fields):
    item = dict(
        task_id=key,
        machine="local",
        source="review",
        complete=True,
        reads=[],
        writes=[],
        exclusive=[],
    )
    item.update(fields)
    return resources.normalize(item, item["machine"], "/example")


def candidate(key, kind="new"):
    return dict(
        id=key,
        eligible=True,
        seat=dict(kind=kind, machine="local"),
        conflicts=[],
        reasons=[],
    )


def select(rows, scopes, remaining=2, busy=(), seats=None):
    return schedule.select(
        rows,
        scopes,
        seats or {},
        busy,
        {("local", "default"): {"machine": "local", "remaining": remaining}},
    )


class ResourceTests(unittest.TestCase):
    def test_paths_and_domains(self):
        a = scope("A", writes=["app/src"])
        self.assertEqual(resources.conflict(a, scope("B", reads=["app"])), "path")
        self.assertEqual(
            resources.conflict(a, scope("B", writes=["App/src/file"])), "path"
        )
        self.assertIsNone(resources.conflict(a, scope("B", reads=["app/src2"])))
        self.assertIsNone(
            resources.conflict(scope("A", reads=["app"]), scope("B", reads=["app"]))
        )
        self.assertEqual(
            resources.conflict(
                scope("A", exclusive=["service:x"]),
                scope("B", machine="remote", exclusive=["service:x"]),
            ),
            "exclusive",
        )
        for change in (
            dict(reads=["../escape"]),
            dict(writes=["/external"]),
            dict(complete=False),
            dict(source=" "),
        ):
            self.assertIsNone(scope("A", **change))

    def test_same_seat(self):
        self.assertEqual(
            select(
                [candidate("A"), candidate("B")],
                {"A": scope("A"), "B": scope("B")},
                seats={"A": "x", "B": "x"},
            )[2],
            ["A"],
        )


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.scopes = {
            k: scope(k, exclusive=["service:x"] if k in "AB" else []) for k in "ABC"
        }

    def test_route_order_conflicts_and_capacity(self):
        for order, expected in (("ABC", ["A", "C"]), ("BAC", ["B", "C"])):
            for scopes in (self.scopes, dict(reversed(list(self.scopes.items())))):
                rows = [candidate(k) for k in order]
                proposed, admitted, selected = select(rows, scopes)
                self.assertEqual(proposed, expected)
                self.assertEqual(admitted, list(order))
                self.assertEqual(selected, expected)
                self.assertEqual(rows[1]["conflicts"][0]["kind"], "exclusive")
        self.assertEqual(
            select([candidate(k) for k in "ABC"], self.scopes, 1)[2], ["A"]
        )
        self.assertEqual(
            select([candidate("A", "reuse"), candidate("C")], self.scopes, 1)[2],
            ["A", "C"],
        )
        self.assertEqual(select([candidate("A")], self.scopes, None)[2], [])

    def test_late_conflict_and_missing_occupant(self):
        for busy in ("B", "unidentified"):
            self.assertEqual(select([candidate("A")], self.scopes, busy=[busy])[2], [])
        self.assertEqual(select([candidate("A")], self.scopes)[2], ["A"])

    def test_unknown_delivery_keeps_occupant(self):
        records = {
            "operations": {
                "op": {"id": "op", "outcome": "unknown", "request": {"task_id": "A"}}
            }
        }
        self.assertEqual(schedule.in_progress([], records), {"A"})

    def test_revocation_wins(self):
        route = {"route_ref": "r", "task_scopes": {}}
        grant = dict(
            route_ref="r",
            task_id="A",
            actor="worker",
            action="parallel",
            source="record",
            status="granted",
        )
        evidence = {"grants": [grant]}
        self.assertTrue(schedule.grant(evidence, route, "A", "worker", "parallel"))
        evidence["grants"].append(grant | {"status": "revoked"})
        self.assertIsNone(schedule.grant(evidence, route, "A", "worker", "parallel"))

    def test_dependencies_human_and_serial_gates(self):
        root = Path("/example")

        def rows(dep, mark=" ", other=" "):
            body = f"# Example\n\n## Stage 01 Delivery\n\n- [{mark}] Inspect @example\n    <!-- lb-task A -->\n    - Depends: {other.strip()}\n- [ ] Review 👱\n    <!-- lb-task B -->\n- [ ] Verify @example\n    <!-- lb-task C -->\n    - Depends: {dep}\n"
            doc = parse_text(body.encode(), root / "test.md", root)
            doc.markdown_authority = True
            return schedule.route_rows(doc, {}, None)[0]

        result = rows("A")
        self.assertIn("human_gate", result[1]["reasons"])
        self.assertIn("serial_gate", result[2]["reasons"])
        self.assertFalse(result[2]["dependencies_met"])
        self.assertTrue(rows("A", "x")[2]["dependencies_met"])
        self.assertIn("dependency_missing", rows("unknown")[2]["reasons"])
        self.assertIn("dependency_cycle", rows("A", other="C")[2]["reasons"])
