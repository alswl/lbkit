import unittest

from logbook_cli.commands.query_output import query_error, query_output, stack_use
from logbook_cli.document import LbError
from logbook_cli.query_contract import QueryFailure
from logbook_cli.services.common import SnapshotChanged


class QueryOutputTests(unittest.TestCase):
    def test_blocked_report_stays_successful_and_normalizes_final_newline(self):
        data = dict(scope={}, decision="blocked", sources=[], gaps=[])
        result = query_output(data, "blocked\n\n")
        self.assertEqual(result.code, 0)
        self.assertEqual(result.text, "blocked\n")
        self.assertEqual(result.value, data)

    def test_existing_errors_keep_their_exit_and_are_redacted(self):
        for code in (1, 2, 3, 4, 5):
            failure = query_error(LbError("private", code), unknown_delivery=True)
            self.assertEqual(failure.code, code)
            self.assertEqual(failure.text, "unknown_delivery\n")
            self.assertNotIn("private", str(failure))
            self.assertFalse(failure.value["gaps"][0]["retry_safe"])
        failure = query_error(SnapshotChanged())
        self.assertEqual((failure.code, failure.text), (4, "inconsistent_snapshot\n"))

    def test_semantic_stack_failure_preserves_scope_and_partial_effects(self):
        scope = {"card_id": "pine", "log_id": "meadow"}
        for reason, code in (("missing_or_ambiguous", 3), ("refused", 4)):
            with self.subTest(reason=reason):
                effects = {"saved": True, "sync_required": True}
                result = query_error(QueryFailure(reason, scope=scope, effects=effects))
                self.assertEqual((result.code, result.text), (code, reason + "\n"))
                self.assertEqual(result.value["scope"], scope)
                self.assertEqual(result.value["effects"], effects)
                self.assertEqual(result.value["gaps"][0]["code"], reason)

    def test_stack_output_keeps_diff_newlines(self):
        data = dict(
            scope={},
            decision="preview",
            sources=["stacks/cards/pine.md"],
            gaps=[],
            sync_required=True,
            diff="@@ -1 +1 @@\n-old\n+new\n",
            preview="token",
        )
        result = stack_use(data)
        self.assertEqual(result.value, data)
        self.assertEqual(
            result.text,
            "preview stacks/cards/pine.md sync_required=True\n"
            "@@ -1 +1 @@\n-old\n+new\npreview token\n",
        )
