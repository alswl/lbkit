import unittest

from logbook_cli.services.dispatch_check import preparation


class DispatchTests(unittest.TestCase):
    def test_original_only(self):
        self.assertEqual(
            preparation(["op"], ["dispatch_authorization"], None, False, False),
            ["reconcile_original_operation"],
        )

    def test_guidance_only(self):
        self.assertEqual(
            preparation([], ["dispatch_authorization"], None, False, False),
            ["dispatch_authorization"],
        )

    def test_reuse(self):
        steps = preparation([], [], "reuse", True, False)
        self.assertEqual(
            steps, ["configure_monitoring", "review_package", "refresh_schedule"]
        )

    def test_term_change(self):
        self.assertEqual(
            preparation([], ["coordinator"], "reuse", True, True), ["coordinator"]
        )
