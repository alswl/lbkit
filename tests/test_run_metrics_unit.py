import unittest
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace

from logbook_cli.render import render_closeout_metrics
from logbook_cli.run_metrics import event_rows
from logbook_cli.services.closeout import state_events


class RunEventHistoryTests(unittest.TestCase):
    def setUp(self):
        self.start = {
            "run_id": "sample-run",
            "event_id": "start",
            "type": "run_start",
            "scope": "logbook",
            "at": "2024-01-01T00:00:00Z",
            "origin": "synthetic",
        }
        self.end = {
            **self.start,
            "event_id": "end",
            "type": "run_end",
            "at": "2024-01-01T00:00:01Z",
        }

    def record(self, events):
        return SimpleNamespace(
            markdown_authority=True,
            legacy_history={"run-event": {"start": self.start}},
            legacy_metadata={"run-event": {"start": self.start.copy()}},
            run_events=events,
        )

    def test_state_events_merges_history_and_current_without_double_counting(self):
        self.assertEqual(
            state_events(self.record([self.start.copy(), self.end])),
            [self.start, self.end],
        )

    def test_persisted_event_shape_validation_does_not_depend_on_readers_clock(self):
        event = {**self.start, "at": "9999-01-01T00:00:00Z"}

        self.assertEqual(event_rows([event], allow_future=True), [event])
        with self.assertRaisesRegex(ValueError, "not in the future"):
            event_rows([event])

    def test_event_replay_accounts_for_json_types_and_ignores_key_order(self):
        original = {**self.start, "reference": "synthetic", "detail": {"flag": True}}
        reordered = dict(reversed(list(original.items())))
        self.assertEqual(event_rows([original, reordered]), [original])
        with self.assertRaisesRegex(ValueError, "conflicting replay of event identity"):
            event_rows([original, {**original, "detail": {"flag": 1}}])

    def test_state_events_refuses_conflicting_historical_identity(self):
        with self.assertRaisesRegex(ValueError, "conflicting replay of event identity"):
            state_events(self.record([{**self.start, "origin": "different"}]))


class CloseoutMetricsRenderTests(unittest.TestCase):
    def setUp(self):
        self.metrics = {
            "run_id": "example-run",
            "event_count": 12,
            "coverage": "complete",
            "wall_seconds": 121.5,
            "wait_seconds": 30.0,
            "interruption_seconds": 10.0,
            "unavailable_union_seconds": 35.0,
            "remaining_wall_seconds": 86.5,
            "known_interval_seconds": {"wait": 30.0, "interruption": 10.0, "union": 35.0},
            "human_interactions": {
                "total": 4,
                "known_total": 4,
                "known_categories": {"gate": 1, "additional": 2, "recovery": 1},
            },
            "first_pass": {"numerator": 3, "denominator": 4, "rate": 0.75},
        }

    def assert_rendered(self, metrics, *expected):
        with redirect_stdout(StringIO()) as output:
            render_closeout_metrics(metrics)
        for line in expected:
            self.assertIn(line, output.getvalue())

    def test_complete_metrics_include_values_and_actual_zero(self):
        self.assert_rendered(
            self.metrics,
            "Metrics coverage: complete",
            "Elapsed: 121.5 s",
            "Wait: 30.0 s",
            "Interruption: 10.0 s",
            "Combined unavailable intervals: 35.0 s",
            "Remaining wall time: 86.5 s",
            "Human interactions: 4 (gate: 1, additional: 2, recovery: 1)",
            "First pass: 3/4 (75.00%)",
        )
        self.assert_rendered(
            {**self.metrics, "first_pass": {"numerator": 0, "denominator": 4, "rate": 0}},
            "First pass: 0/4 (0.00%)",
        )

    def test_partial_metrics_keep_known_counts_and_explain_gaps(self):
        self.assert_rendered(
            {
                **self.metrics,
                "coverage": "partial",
                "wait_seconds": None,
                "interruption_seconds": None,
                "unavailable_union_seconds": None,
                "remaining_wall_seconds": None,
                "human_interactions": {
                    **self.metrics["human_interactions"],
                    "total": None,
                },
                "first_pass": {
                    "numerator": None,
                    "known_numerator": 3,
                    "denominator": 4,
                    "rate": None,
                },
            },
            "Elapsed: 121.5 s",
            "Wait: unknown (event coverage is partial)",
            "Known interval seconds: wait 30.0, interruption 10.0, combined 35.0",
            "Human interactions: unknown (event coverage is partial, 4 known)",
            "First pass: unknown (3 known)/4 (rate unknown: incomplete first-pass outcomes)",
        )

    def test_unknown_metrics_show_reason(self):
        self.assert_rendered(
            {"coverage": "unknown", "reason": "select --run-id", "run_ids": ["example-run"]},
            "Metrics coverage: unknown (select --run-id)",
            "Available run IDs: example-run",
        )
        self.assert_rendered(
            {
                **self.metrics,
                "wait_seconds": None,
                "first_pass": {"numerator": 0, "denominator": 0, "rate": None},
            },
            "Wait: unknown (wait or interruption endpoints incomplete)",
            "First pass: 0/0 (rate unknown: no recorded first outcomes)",
        )


if __name__ == "__main__":
    unittest.main()
