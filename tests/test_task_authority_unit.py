from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from logbook_cli import task_authority as policy
from logbook_cli.document import LbError
from logbook_cli.services import task_authority as service

BEFORE = "2026-01-01T00:00:00Z"
DURING = "2026-01-02T00:00:00Z"
AFTER = "2026-01-03T00:00:00Z"
EXPIRY = "2026-01-05T00:00:00Z"
TASK = SimpleNamespace(
    text="Edit @orchard [external @harbor](https://example.invalid/@harbor)",
    annotations=[],
    human=False,
    effective_state="pending",
)
GRANT = {
    "id": "grant-edit",
    "kind": "grant",
    "basis": "approved parser edit",
    "repositories": ["orchard"],
    "operations": ["edit"],
    "expires_at": EXPIRY,
    "subject_id": "captain-fir",
    "session_id": "session-fir",
}
REVOKE = {
    "id": "revoke-edit",
    "kind": "revoke",
    "basis": "operator withdrew approval",
    "grant_id": "grant-edit",
}
RESULT = {
    "id": "observed-result",
    "kind": "result",
    "basis": "checked versioned artifact",
    "repositories": ["orchard"],
    "actor": "captain",
    "operation": "edit",
    "subject_id": "captain-fir",
    "performed_at": DURING,
    "ref": "artifact",
}


def entry(event, at):
    return {
        "event": event,
        "recorded_at": at,
        "criteria": service.criteria(TASK),
        "signature_sha256": "a" * 64,
    }


class TaskAuthorityUnitTest(TestCase):
    def test_reference_does_not_change_single_repository_role(self):
        self.assertEqual(
            policy.effective_scope(TASK, [])[:4],
            (["orchard"], "single_repo", "sailor", "SINGLE_REPOSITORY"),
        )
        referenced = SimpleNamespace(
            text="Read `@harbor` https://example.invalid/?@grove"
        )
        self.assertEqual(policy.repositories(referenced), [])

    def test_multi_repository_needs_an_explicit_scope(self):
        joint = SimpleNamespace(text="Verify @orchard @harbor", human=False)
        self.assertIsNone(policy.effective_scope(joint, [])[2])
        scope = {
            "id": "joint-read",
            "kind": "scope",
            "scope": "joint",
            "basis": "one synchronized cutover observation",
            "repositories": ["orchard", "harbor"],
            "subject_id": "captain-fir",
            "session_id": "session-fir",
            "operations": ["read"],
            "excluded_subjects": [],
        }
        policy.validate_event(scope, [])
        self.assertEqual(
            policy.effective_scope(joint, [entry(scope, BEFORE)])[2], "captain"
        )

    def test_revocation_and_expiry_preserve_the_prior_grant(self):
        journal = [entry(GRANT, BEFORE), entry(REVOKE, AFTER)]
        policy.validate_journal(journal)
        self.assertEqual(
            policy.grants_at(journal, ["orchard"], policy.instant(DURING)), [GRANT]
        )
        self.assertEqual(
            policy.grants_at(journal, ["orchard"], policy.instant(AFTER)), []
        )
        self.assertEqual(
            policy.grants_at(journal[:1], ["orchard"], policy.instant(EXPIRY)), []
        )
        with self.assertRaises(LbError):
            policy.validate_event({**REVOKE, "id": "other-revoke"}, journal)

    def test_late_grant_does_not_authorize_reported_result(self):
        runtime = {
            "result_sources": {
                "artifact": {
                    "source": {"subject_id": "captain-fir"},
                    "observed_at": AFTER,
                }
            },
        }
        self.assertEqual(
            service.assess_result(
                TASK, runtime, [entry(GRANT, AFTER)], RESULT, policy.instant(AFTER)
            ),
            {"status": "unauthorized"},
        )
        self.assertEqual(
            service.assess_result(
                TASK, runtime, [entry(GRANT, BEFORE)], RESULT, policy.instant(AFTER)
            ),
            {"status": "authorized", "basis_ref": "grant-edit"},
        )

    @patch.object(service, "task_dependencies", return_value=[])
    @patch.object(service, "require_preflight_clear")
    @patch.object(service, "get", return_value={"value": "active"})
    @patch.object(service, "guidance_held", return_value=False)
    @patch.object(service, "caller", return_value={"session_id": "session-fir"})
    def test_check_requires_scope_operation_and_live_identity(self, caller, held, *_):
        def check(grants, operation):
            return service.decision(
                SimpleNamespace(markdown_authority=True, sync_status="synced"),
                TASK,
                "parser",
                {},
                {},
                None,
                policy.effective_scope(TASK, []),
                grants,
                "captain",
                operation,
                ["orchard"],
            )

        self.assertEqual(check([], "edit"), "CAPTAIN_EXECUTION_NOT_AUTHORIZED")
        self.assertEqual(check([GRANT], "test"), "OPERATION_NOT_GRANTED")
        self.assertEqual(check([GRANT], "edit"), "ALLOWED")
        caller.return_value = {"session_id": "replacement-session"}
        self.assertEqual(check([GRANT], "edit"), "LIVE_IDENTITY_UNVERIFIED")
        held.return_value = True
        self.assertEqual(check([GRANT], "edit"), "GUIDANCE_HOLD")
