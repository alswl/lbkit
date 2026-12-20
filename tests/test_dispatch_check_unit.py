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

    def test_unknown_capacity_never_suggests_a_new_seat(self):
        from logbook_cli.services.dispatch_check import capacity_gap

        capacity = {"remaining": None, "unresolved": [], "occupied": {("server", "p")}}
        self.assertEqual(capacity_gap(capacity, None), "verify_capacity")
        self.assertIsNone(capacity_gap(capacity, ("server", "p")))
        self.assertEqual(capacity_gap(capacity, ("server", "other")), "verify_binding")
        capacity["remaining"] = 0
        self.assertEqual(capacity_gap(capacity, None), "wait_for_capacity")
        capacity["remaining"] = 1
        self.assertIsNone(capacity_gap(capacity, None))
