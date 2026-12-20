import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

from logbook_cli import configuration
from logbook_cli.commands.herdr_proxy import classify
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services import herdr_capacity as capacity


def profile(identity, label, target):
    return {
        "id": identity,
        "label": label,
        "target": target,
        "session": "default",
        "enabled": True,
    }


class CapacityPolicyTests(unittest.TestCase):
    def test_types_and_optional_defaults(self):
        def validate(policy):
            return configuration.validate(
                {
                    "version": configuration.VERSION,
                    "settings": {"limits": {"execution_seats": policy}},
                    "agents": {},
                }
            )

        validate({})
        validate({"default": 0, "machines": {"local": None, "Pine worker": 5}})
        for value in (True, -1, "3", 2.5):
            with self.subTest(value=value), self.assertRaises(LbError):
                validate({"default": value})
        for value in (None, {"machines": None}, {"machines": {"": 1}}, {"typo": 2}):
            with self.subTest(value=value), self.assertRaises(LbError):
                validate(value)

    def test_aliases_pin_and_invalid_or_duplicate_profiles_refuse(self):
        profiles = [profile("worker-01", "Pine", "worker.example")]
        self.assertEqual(capacity.resolve("Pine", profiles), ("worker-01", "default"))
        self.assertEqual(
            capacity.overrides({"machines": {"Pine": 3}}, profiles), {"worker-01": 3}
        )
        for selectors in ({"unknown": 1}, {"Pine": 1, "worker-01": 2}):
            with self.subTest(selectors=selectors), self.assertRaises(LbError):
                capacity.overrides({"machines": selectors}, profiles)
        for other in (
            profile("worker-02", "Pine", "other.example"),
            profile("worker-02", "Another", "worker.example"),
        ):
            with self.subTest(other=other), self.assertRaises(LbError):
                capacity.resolve("Pine", profiles + [other])

    def test_managed_classifier_retains_refusal_on_ambiguous_creation(self):
        self.assertEqual(classify(["tab", "create", "--unknown"]), ("tab", None))
        self.assertEqual(
            classify(["--machine", "Pine", "--machine", "Oak", "pane", "split"]),
            ("pane", None),
        )
        self.assertIsNone(classify(["tab", "create", "--help"]))
        self.assertIsNone(classify(["pane", "run", "w1:p1", "tab create"]))


class SeatInventoryTests(unittest.TestCase):
    def test_live_agent_and_reserved_pane_count_once_across_servers(self):
        live = {
            "default": {
                "w1:p1": {
                    "agent": "codex",
                    "agent_status": "done",
                    "terminal_id": "t1",
                },
                "w1:p2": {"terminal_id": "t2", "agent_status": "unknown"},
                "w1:p3": {"terminal_id": "t3", "agent": "unknown", "agent_status": "unknown"},
                "w1:p4": {"terminal_id": "replacement"},
            },
            "review": {"w1:p1": {"agent": "codex", "agent_status": "working"}},
        }
        entries = {
            "same": {"server": "default", "pane": "w1:p1", "terminal": "t1"},
            "wrapper": {"server": "default", "pane": "w1:p2", "terminal": "t2"},
            "closed": {"server": "default", "pane": "w1:p9"},
            "replaced": {"server": "default", "pane": "w1:p4", "terminal": "old"},
            "uncertain": {"server": "review", "pane": None},
        }
        occupied, retained, unresolved = capacity.snapshot(live, entries)
        self.assertEqual(
            occupied, {("default", "w1:p1"), ("default", "w1:p2"), ("review", "w1:p1")}
        )
        self.assertEqual(set(retained), {"same", "wrapper", "uncertain"})
        self.assertEqual(unresolved, ["uncertain"])

    @patch.object(capacity, "journal")
    @patch.object(capacity, "inventory")
    @patch.object(capacity, "machine_profiles")
    @patch.object(capacity, "policy")
    def test_report_counts_same_native_handle_on_different_machines(
        self, policy, profiles, inventory, journal
    ):
        policy.return_value = {"default": 1, "machines": {"Oak": 2}}
        profiles.return_value = [
            profile("worker-01", "Pine", "pine.example"),
            profile("worker-02", "Oak", "oak.example"),
        ]
        journal.return_value.__enter__.return_value = ({}, None)
        inventory.return_value = {"default": {"w1:p1": {"agent": "codex"}}}
        with patch.object(
            capacity.herdr,
            "invoke",
            return_value={
                "server": {"session": "default", "running": True},
            },
        ):
            rows = capacity.report(".").value["machines"]
        self.assertEqual(
            [(r["machine"], r["active"], r["limit"], r["remaining"]) for r in rows],
            [
                ("local", 1, 1, 0),
                ("worker-01", 1, 1, 0),
                ("worker-02", 1, 2, 1),
            ],
        )


class SeatAdmissionTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.base = Path(tmp)
        self.panes = {}
        self.limit = 1
        self.enterContext(
            patch.object(capacity, "state_directory", return_value=self.base)
        )
        self.enterContext(
            patch.object(
                capacity, "policy", side_effect=lambda _: {"default": self.limit}
            )
        )
        self.enterContext(
            patch.object(
                capacity,
                "selected",
                side_effect=lambda config, *_: ("local", "default", config["default"]),
            )
        )
        self.enterContext(
            patch.object(capacity, "inventory", return_value={"default": self.panes})
        )
        self.enterContext(
            patch.object(capacity, "server_inventory", return_value=self.panes)
        )

    def test_unknown_effect_prevents_retry_with_unused_capacity(self):
        self.limit = 3
        with capacity.allocate(self.base, "local") as (_, _, operation, _):
            pass
        with self.assertRaisesRegex(LbError, operation):
            with capacity.allocate(self.base, "local"):
                self.fail("an unresolved operation allowed allocation")

    def test_decrease_preserves_occupancy_until_live_disappearance(self):
        with capacity.allocate(self.base, "local") as (_, _, _, bind):
            self.panes["w1:p1"] = {"terminal_id": "term"}
            bind("w1:p1", "term")
        self.limit = 0
        with self.assertRaisesRegex(LbError, "active=1 limit=0"):
            with capacity.allocate(self.base, "local"):
                self.fail("zero allowed additional allocation")
        self.limit = 1
        self.panes.clear()
        with capacity.allocate(self.base, "local") as (_, _, _, bind):
            self.panes["w1:p2"] = {}
            bind("w1:p2")

    def test_unverified_receipt_and_uncertain_runtime_start_block_reallocation(self):
        self.limit = 3
        with capacity.allocate(self.base, "local") as (_, _, operation, bind):
            with self.assertRaisesRegex(LbError, "not visible"):
                bind("w1:p1")
        with (
            self.assertRaisesRegex(LbError, operation),
            capacity.allocate(self.base, "local"),
        ):
            self.fail("unverified receipt allowed a second attempt")
        capacity.reconcile(
            str(self.base), "local", operation, None, True, False, "operator checked"
        )
        with capacity.allocate(self.base, "local") as (_, _, operation, bind):
            self.panes["w1:p2"] = {}
            bind("w1:p2", starting=True)
        with (
            self.assertRaisesRegex(LbError, operation),
            capacity.allocate(self.base, "local"),
        ):
            self.fail("uncertain runtime start allowed a second attempt")
        capacity.reconcile(
            str(self.base),
            "local",
            operation,
            "w1:p2",
            False,
            False,
            "runtime inspected",
        )
        with capacity.allocate(self.base, "local") as (_, _, _, bind):
            self.panes["w1:p3"] = {}
            bind("w1:p3")

    def test_competing_allocation_observes_durable_first_reservation(self):
        entered = Event()
        attempted = Event()

        def first():
            with capacity.allocate(self.base, "local") as (_, _, _, bind):
                entered.set()
                self.assertTrue(attempted.wait(5))
                self.panes["w1:p1"] = {"terminal_id": "term"}
                bind("w1:p1", "term")

        def second():
            self.assertTrue(entered.wait(5))
            attempted.set()
            try:
                with capacity.allocate(self.base, "local"):
                    self.fail("both attempts were admitted for one seat")
            except LbError as exc:
                return exc.code, exc.message
            return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            first_result = pool.submit(first)
            second_result = pool.submit(second)
            first_result.result(timeout=10)
            code, message = second_result.result(timeout=10)
        self.assertEqual(code, EXIT_REFUSED)
        self.assertIn("active=1 limit=1 remaining=0", message)


class ScheduleInventoryTests(unittest.TestCase):
    def test_aliases_share_inventory_and_reservations_only_within_a_scan(self):
        from contextlib import nullcontext

        targets = {("remote", "default"), ("r1", "default")}
        entries = {"reservation": {"server": "default", "pane": "w1:p1"}}
        panes = {
            "default": {
                "w1:p1": {"agent": "codex"},
                "w1:p2": {"agent_status": "working"},
                "w1:p3": {},
            }
        }
        with (
            patch.object(capacity, "policy", return_value={"default": 4}),
            patch.object(
                capacity,
                "machine_profiles",
                return_value=[
                    profile("r1", "remote", "one"),
                    profile("r2", "other", "two"),
                ],
            ) as profiles,
            patch.object(
                capacity, "journal", return_value=nullcontext((entries, None))
            ),
            patch.object(capacity, "inventory", return_value=panes) as inventory,
        ):
            self.assertEqual(
                capacity.schedule_capacity(Path(), targets, [], live=False), {}
            )
            profiles.assert_not_called()
            inventory.assert_not_called()
            for attempt in (1, 2):
                result = capacity.schedule_capacity(
                    Path(),
                    targets,
                    [("r1", "default", "w1:p1"), ("remote", "default", "w1:p4")],
                    live=True,
                )
                self.assertEqual(inventory.call_count, attempt)
                self.assertEqual(inventory.call_args.args, ("r1", "default"))
                self.assertEqual(result["remote", "default"]["active"], 3)
                self.assertEqual(result["r1", "default"]["remaining"], 1)
            entries["lost"] = {"server": "default", "pane": None}
            result = capacity.schedule_capacity(Path(), targets, [], live=True)
            self.assertIsNone(result["r1", "default"]["remaining"])
            self.assertEqual(result["r1", "default"]["unresolved"], ["lost"])
            inventory.reset_mock()
            inventory.side_effect = LbError("unavailable")
            self.assertEqual(
                capacity.schedule_capacity(Path(), targets, [], live=True), {}
            )
            inventory.assert_called_once_with("r1", "default")
