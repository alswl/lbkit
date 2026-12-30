import json
import subprocess
import tempfile
import unittest
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from logbook_cli.adapters import monitoring_wake as transport
from logbook_cli.adapters import orca
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services import monitoring_wake as wake

BINDING = {"session_id": "sample-worker"}
LEASE = {
    "id": "lease",
    "channel": "tui-queue",
    "expires_at": "2090-01-01T00:00:00Z",
    "authority": {"run_id": "run"},
    "recipient": {
        "identity": {"session_id": "native-tui"},
        "cwd": "/example/run",
        "home": "/example/home",
    },
}


def event(identifier, source="inbox_deadline"):
    return {
        "id": identifier,
        "handling": "pending",
        "observation": {"binding": BINDING, "source": source, "kind": "deadline"},
        "history": [],
    }


def value():
    return {
        "targets": [{"binding": BINDING}],
        "events": [event("first"), event("second"), event("bare-idle", "unattributed")],
        "answers": [],
        "inbox": {
            "state": "ready",
            "generation": 12,
            "wake": {"registration": LEASE, "signers_sha256": "signers"},
        },
    }


class NativeTransportTests(unittest.TestCase):
    def test_queue_targets_native_uuid_and_warning_is_not_confirmation(self):
        with patch.object(
            transport.subprocess,
            "run",
            return_value=SimpleNamespace(
                returncode=0,
                stderr=b"active writer",
                stdout=b"",
            ),
        ) as call:
            result = transport.queue("/example/codex", LEASE["recipient"], "locator")
        self.assertEqual(
            call.call_args.args[0],
            [
                "/example/codex",
                "queue",
                "--thread",
                "native-tui",
                "--resume",
                "--message",
                "locator",
            ],
        )
        self.assertEqual(call.call_args.kwargs["env"]["CODEX_HOME"], "/example/home")
        self.assertEqual(result, {"state": "unknown", "exit": 0, "warning": True})

    def test_orca_mail_is_question_to_native_chat_without_terminal_input(self):
        command = orca.notification_command(
            "/example/orca",
            "orca_session_id:exact-chat",
            "notice",
            Path("/example/private/receipt"),
            Path("/example/private/sender"),
            monitoring_body="only a locator",
        )
        self.assertIn("orchestration send", command)
        self.assertIn("--type question --to orca_session_id:exact-chat", command)
        self.assertNotIn("terminal send", command)
        self.assertNotIn("--interrupt", command)
        self.assertNotIn("--focus", command)

    def test_orca_direct_uses_request_id_wait_and_never_steers(self):
        with patch.object(
            transport,
            "exact_request",
            side_effect=[
                {"requestId": "id-1"},
                {"state": "done", "turn": "own", "outcome": "success"},
            ],
        ) as call:
            binding = {"session_id": "orca_session_id:chat"}
            result = transport.direct("orca", binding, "locator")
            receipt = transport.wait_direct("orca", binding, result["request_id"])
        self.assertEqual(
            call.call_args_list[0].args[2:],
            ("agent", "send", "orca_session_id:chat", "locator"),
        )
        self.assertEqual(
            call.call_args_list[1].args[2:], ("agent", "wait", "id-1", "--timeout", "5")
        )
        self.assertEqual(receipt["outcome"], "success")

    def test_console_account_and_not_ps_env_isolation_gate(self):
        with (
            patch.object(transport.sys, "platform", "darwin"),
            patch.object(transport.os, "getuid", return_value=501),
            patch.object(
                transport.Path,
                "stat",
                return_value=SimpleNamespace(
                    st_mode=0o20600,
                    st_uid=501,
                ),
            ) as console,
        ):
            with self.assertRaisesRegex(LbError, "background account"):
                transport.isolation()
            console.return_value.st_uid = 502
            transport.isolation()

    def test_journal_requires_native_typed_user_record_not_assistant_quote(self):
        session = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        rows = [
            {"type": "session_meta", "payload": {"id": session, "cwd": "/example/run"}},
            {
                "type": "event_msg",
                "payload": {"type": "task_started", "turn_id": "first"},
            },
            {
                "type": "event_msg",
                "payload": {
                    "type": "task_complete",
                    "turn_id": "first",
                    "last_agent_message": "marker",
                },
            },
            {
                "type": "event_msg",
                "payload": {"type": "task_started", "turn_id": "wake"},
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "locator"}],
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "other"}],
                },
            },
        ]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "sessions" / "2025" / "01" / "02"
            directory.mkdir(parents=True)
            path = directory / f"rollout-{session}.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            task, completed = transport.codex_journal(
                session, "/example/run", temporary
            )
            self.assertEqual(completed["final"], "marker")
            self.assertEqual(task["id"], "wake")
            self.assertEqual(
                task["inputs"], {wake.hashlib.sha256(b"other").hexdigest()}
            )


class WakeJournalTests(unittest.TestCase):
    def test_atomic_intent_batches_distinct_receipts_and_only_the_lead_owns_prefix(
        self,
    ):
        current = value()
        notice, message = wake.propose(
            current, 12, {"prefix": "private"}, {"first", "second", "bare-idle"}
        )
        self.assertEqual(len(message.splitlines()), 1)
        self.assertNotIn("sample-worker", message)
        lead, follower, unrelated = current["events"]
        self.assertEqual(lead["notification"]["id"], notice)
        self.assertEqual(follower["notification"]["id"], notice)
        self.assertNotIn("baseline", follower["notification"])
        self.assertNotIn("notification", unrelated)
        self.assertIsNone(wake.propose(current, 12, None, {"bare-idle"}))

    def test_ambiguous_submission_keeps_intent_and_resume_cannot_replay(self):
        state = value()

        def commit(doc, expected, mutate, **kwargs):
            mutate(state)

        with (
            patch.object(
                wake.async_monitoring, "snapshot", side_effect=lambda doc: (state, "v")
            ),
            patch.object(wake.async_monitoring, "run_scope"),
            patch.object(wake.async_monitoring, "require_scope"),
            patch.object(
                wake.run_ownership, "transport_fence", return_value=nullcontext()
            ),
            patch.object(wake.observation, "_change", side_effect=commit),
            patch.object(wake, "signers_digest", return_value="signers"),
            patch.object(wake, "verify_grant"),
            patch.object(wake, "ready", return_value=("codex", None)),
            patch.object(wake.adapter, "isolation"),
            patch.object(
                wake.adapter, "queue", side_effect=subprocess.TimeoutExpired("codex", 1)
            ) as queue,
        ):
            wake.send(object(), 12)
            self.assertEqual(state["events"][0]["notification"]["state"], "unknown")
            state["inbox"]["generation"] = 13
            wake.send(object(), 13)
            queue.assert_called_once()

    def test_unverified_draft_boundary_leaves_events_unoffered(self):
        state = value()
        with (
            patch.object(wake.async_monitoring, "snapshot", return_value=(state, "v")),
            patch.object(wake.async_monitoring, "run_scope"),
            patch.object(wake.async_monitoring, "require_scope"),
            patch.object(
                wake.run_ownership, "transport_fence", return_value=nullcontext()
            ),
            patch.object(
                wake.observation,
                "_change",
                side_effect=lambda d, v, mutate, **kw: mutate(state),
            ),
            patch.object(wake, "signers_digest", return_value="signers"),
            patch.object(wake, "verify_grant"),
            patch.object(
                wake,
                "ready",
                side_effect=LbError("isolation not verified", EXIT_REFUSED),
            ),
            patch.object(wake.adapter, "queue") as queue,
        ):
            wake.send(object(), 12)
        self.assertEqual(state["inbox"]["wake_blocked"], "isolation not verified")
        self.assertFalse(any("notification" in row for row in state["events"]))
        queue.assert_not_called()

    def test_native_read_and_actual_first_action_are_separate_atomic_operations(self):
        state = value()
        notice, _ = wake.propose(state, 12, None, {"first", "second"})

        def commit(doc, expected, mutate, **kwargs):
            mutate(state)
            return state, "updated"

        with (
            patch.object(wake, "load", return_value=object()),
            patch.object(wake.async_monitoring, "snapshot", return_value=(state, "v")),
            patch.object(wake.async_monitoring, "control"),
            patch.object(wake, "read_notice", return_value="native-turn"),
            patch.object(wake.observation, "_change", side_effect=commit),
            patch.object(wake.observation, "action_lock", return_value=nullcontext()),
            patch.object(
                wake.agent_observation,
                "_input",
                return_value={
                    "reason": "review required",
                    "responsible_party": "Coordinator",
                },
            ),
        ):
            wake.consume(".", "Run.md", "first", notice, "v")
            before = deepcopy(state["events"][0])
            self.assertEqual(before["notification"]["state"], "read")
            self.assertNotIn("first_action", before["notification"])
            wake.consume(
                ".",
                "Run.md",
                "first",
                notice,
                "v",
                "action-1",
                "first",
                "defer",
                "action.json",
            )
        first = state["events"][0]
        self.assertEqual(first["handling"], "deferred")
        self.assertEqual(first["notification"]["state"], "handled")
        self.assertEqual(
            first["notification"]["first_action"]["at"], first["history"][0]["at"]
        )
        self.assertEqual(first["history"][0]["wake_attempt"], notice)
        self.assertEqual(state["events"][1]["notification"]["state"], "read")
