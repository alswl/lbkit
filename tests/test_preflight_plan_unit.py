import unittest

from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services.preflight_plan import grant_source


class PreflightGrantTests(unittest.TestCase):
    def setUp(self):
        self.scope = {"route_ref": "route", "task_scopes": {"catalog": "scope"}}
        self.plan = {
            "actor": "sailor",
            "scope_ref": "scope",
            "candidate_ref": "catalog-v1",
            "checks": [{"check_id": "format", "subject_id": None}],
        }
        self.grant = {
            "id": "grant-a",
            "task_id": "catalog",
            "scope": "catalog",
            "route_ref": "scope",
            "action": "preflight-plan",
            "status": "granted",
            "source": "example decision",
            "actor": self.plan["actor"],
            "candidate_ref": self.plan["candidate_ref"],
            "checks": self.plan["checks"],
        }

    def source(self, grants, *, diagnose=True):
        evidence = {
            "confirmations": [
                {"route_ref": "route", "status": "confirmed", "source": "review"}
            ],
            "grants": grants,
        }
        return grant_source(evidence, self.scope, "catalog", self.plan, diagnose=diagnose)

    def refusal(self, grants, *, diagnose=True):
        with self.assertRaises(LbError) as error:
            self.source(grants, diagnose=diagnose)
        self.assertEqual(error.exception.code, EXIT_REFUSED)
        return error.exception.message

    def test_missing_current_grant_ignores_inapplicable_approvals(self):
        grants = [
            {**self.grant, "actor": "other"},
            {**self.grant, "id": "stale", "route_ref": "old-scope"},
            {**self.grant, "id": "dispatch", "action": "dispatch"},
        ]
        self.assertIn("missing current preflight-plan grant", self.refusal(grants))

    def test_conflict_includes_sorted_ids_and_check_details(self):
        other = {**self.grant, "id": "grant-b", "checks": []}
        message = self.refusal([other, self.grant])
        self.assertEqual(message, self.refusal([self.grant, other]))
        self.assertEqual(
            message,
            'conflicting current preflight-plan grants: grant "grant-a" '
            '(checks=[{"check_id": "format", "subject_id": null}]), '
            'grant "grant-b" (checks=[])',
        )
        self.assertEqual(
            self.refusal([self.grant, other], diagnose=False),
            "record authorization for this exact preflight check set",
        )

    def test_same_checks_with_different_sources_still_conflict(self):
        other = {**self.grant, "id": "grant-b", "source": "other decision"}
        message = self.refusal([self.grant, other])
        self.assertIn('grant "grant-a" (source="example decision")', message)
        self.assertIn('grant "grant-b" (source="other decision")', message)

    def test_reports_all_mismatched_fields_and_handles_legacy_idless_grant(self):
        grant = {key: value for key, value in self.grant.items() if key != "id"}
        self.assertEqual(self.source([grant]), "example decision")
        message = self.refusal([{**grant, "candidate_ref": "catalog-v2", "checks": []}])
        self.assertEqual(
            message,
            'preflight-plan grant mismatch: grant with source "example decision" '
            '(candidate_ref: declared="catalog-v1", granted="catalog-v2", '
            'checks: declared=[{"check_id": "format", "subject_id": null}], granted=[])',
        )

    def test_superseded_conflict_clears_and_stale_revocation_still_blocks(self):
        other = {**self.grant, "id": "grant-b", "checks": []}
        revised = {**self.grant, "id": "grant-b-revised", "supersedes": "grant-b"}
        grants = [self.grant, other, revised]
        self.assertEqual(self.source(grants), "example decision")
        revoked = {**other, "id": "revoked", "route_ref": "old-scope", "status": "revoked"}
        self.assertIn('authorization is revoked by grant "revoked"', self.refusal([*grants, revoked]))
