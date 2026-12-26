import unittest
from pathlib import Path

from logbook_cli.repository import markdown_document
from logbook_cli.services.briefing import summarize
from logbook_cli.services.common import QuerySnapshot
from logbook_cli.views import briefing_counts


def document(body):
    return markdown_document(
        ("# Example\n\n## Stage 01 Delivery\n\n" + body).encode(),
        Path("/example/test.md"),
        Path("/example"),
    )


class BriefingTests(unittest.TestCase):
    def test_empty(self):
        counts, stages = briefing_counts(document(""))
        self.assertIsNone(counts["completion_percent"])
        self.assertIsNone(stages[0]["counts"]["completion_percent"])

    def test_effective_states_and_subsets(self):
        doc = document(
            "- [!] Paused @example\n- [x] Done\n- [ ] Decide 👱\n- [-] Skip\n    - Resolution: cancelled: choice — reason [task-sha256:28d03596d24eeb4eab2d6fe21ca1cb95be7cb1fa6f92933db05e2cc4f4cdfa06]\n"
        )
        counts, _ = briefing_counts(doc)
        self.assertEqual(counts["completion_percent"], 25)
        self.assertEqual(counts["human_pending"], 1)
        self.assertEqual(
            counts["states"], {"pause": 1, "done": 1, "pending": 1, "cancelled": 1}
        )

    def test_no_projection_double_count(self):
        doc = document("- [ ] Decide 👱\n    <!-- lb-task A -->\n")
        doc.sync_status = "stale"
        snapshot = QuerySnapshot(
            doc,
            {"operations": {}, "facts": [], "tasks": {}},
            "version",
            run={"documents": {"old": {}}},
        )
        result = summarize(snapshot, {}, None)
        self.assertEqual(result["counts"]["total"], 1)
        self.assertEqual(result["next"]["owner"], "Admiral")
        self.assertIsNone(result["next"]["authorized"])
        self.assertEqual(result["freshness"]["projection"], "stale")
