import unittest

from logbook_cli.services.overview import diagram, ordered, validate


class OverviewTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(
            id="A01",
            task="A",
            lane="Review",
            action="Read",
            status="Done",
            evidence="D1",
        )
        self.stage = dict(title="Build", dependencies=[], activities=[self.row])
        self.mapping = dict(title="Test", lang="en", stages=[self.stage])
        self.route = [
            ("Build", [dict(id="A", locator={"line": 7, "path": "example.md"})])
        ]

    def test_duplicate(self):
        self.stage["activities"].append(dict(self.row, id="a01"))
        with self.assertRaises(ValueError):
            validate(self.mapping, self.route)

    def test_unknown(self):
        validate(self.mapping, self.route)
        self.assertIn("Note 1", diagram(self.stage))
        self.assertNotIn("-->", diagram(self.stage))

    def test_wrong_stage(self):
        self.stage["title"] = "Other"
        with self.assertRaises(ValueError):
            validate(self.mapping, self.route)

    def test_partial(self):
        second = dict(self.row, id="A02", evidence="D2")
        self.assertTrue(ordered("A01 · Done · D1", [self.row]))
        self.assertFalse(ordered("A02 Done D2 A01 Done D1", [self.row, second]))
        self.assertFalse(ordered("A01 Done D2", [self.row]))

    def test_known_and_unknown_endpoints(self):
        first = dict(self.row, id="A00", **{"from": "Captain", "to": "Reviewer"})
        self.stage["activities"].insert(0, first)
        validate(self.mapping, self.route)
        source = self.stage["mermaid"]
        self.assertEqual(source.count("->>"), 1)
        self.assertIn("Note over L0,L1: A01", source)
