import base64
import hashlib
import io
import json
import subprocess
import tempfile
import threading
import unittest
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from logbook_cli.adapters import codex_queue, orca
from logbook_cli.adapters import monitoring_wake as transport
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
            "scope": LEASE["authority"],
            "wake": {
                "registration": LEASE,
                "signers_sha256": "signers",
                "submission_probe": True,
            },
        },
    }


class NativeTransportTests(unittest.TestCase):
    def test_native_rpc_error_keeps_the_product_refusal_code(self):
        reply = b'{"id":1,"error":{"code":-32000,"message":"native rejection"}}'
        socket = Mock()
        socket.makefile.return_value = io.BytesIO(bytes([129, len(reply)]) + reply)
        with self.assertRaises(codex_queue.RPCError) as raised:
            codex_queue.Connection(socket).rpc("initialize", {})
        self.assertEqual(raised.exception.code, EXIT_REFUSED)
        self.assertEqual(raised.exception.rpc_code, -32000)

    def test_app_server_upgrade_and_bounded_masked_rpc(self):
        key = b"c" * 16
        accept = base64.b64encode(
            hashlib.sha1(
                base64.b64encode(key) + codex_queue.WEBSOCKET_GUID,
            ).digest()
        )
        response = b'{"id":1,"result":{"ok":true}}'
        sock = Mock()
        sock.makefile.return_value = io.BytesIO(
            b"HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: "
            + accept
            + b"\r\n\r\n"
            + bytes([129, len(response)])
            + response
        )
        connection = codex_queue.Connection(sock)
        with patch.object(codex_queue.os, "urandom", side_effect=[key, b"mask"]):
            connection.handshake()
            self.assertEqual(
                connection.rpc("thread/read", {"threadId": "example"}), {"ok": True}
            )
        frame = sock.sendall.call_args.args[0]
        self.assertTrue(frame[1] & 128)
        self.assertEqual(
            json.loads(
                bytes(byte ^ b"mask"[n % 4] for n, byte in enumerate(frame[6:]))
            )["method"],
            "thread/read",
        )

    def test_codex_queue_client_id_joins_only_the_exact_turn(self):
        recipient = {
            "identity": {"session_id": "uuid"},
            "cwd": "/example/run",
            "journal_path": "/example/rollout.jsonl",
        }
        native_thread = {
            "thread": {
                "id": "uuid",
                "cwd": recipient["cwd"],
                "path": recipient["journal_path"],
                "status": {"type": "idle"},
            }
        }
        content = codex_queue.user_input("locator")
        connection = Mock()
        connection.rpc.side_effect = [
            native_thread,
            {
                "queuedSubmission": {
                    "id": "native-queue",
                    "clientUserMessageId": "notice",
                    "input": content,
                }
            },
        ]
        with (
            patch.object(
                codex_queue, "app_server", return_value=nullcontext((connection, {}))
            ),
            patch.object(
                codex_queue, "uuid4", return_value=SimpleNamespace(hex="notice")
            ),
        ):
            self.assertEqual(
                codex_queue.enqueue("codex", recipient, "locator")["queue_id"],
                "native-queue",
            )
            self.assertEqual(
                [call.args[0] for call in connection.rpc.call_args_list],
                ["thread/read", "thread/queue/add"],
            )
            native_thread["thread"]["status"]["type"] = "active"
            item = {"type": "userMessage", "content": content, "clientId": "copied"}
            result = {"data": [{"turnId": "turn", "item": item}]}
            connection.rpc.side_effect = [native_thread, result, native_thread, result]
            digest = transport.input_digest("notice")
            with self.assertRaises(LbError):
                codex_queue.verify_input("codex", recipient, "turn", digest, "locator")
            item["clientId"] = "notice"
            codex_queue.verify_input("codex", recipient, "turn", digest, "locator")
            connection.rpc.side_effect = [native_thread, result]
            codex_queue.verify_registration(
                connection,
                recipient,
                {"id": "turn", "first_input": transport.input_digest("locator")},
            )

    def test_queue_reads_without_add_fail_capability_check(self):
        connection = Mock()
        recipient = {"identity": {"session_id": "original"}}
        empty = {"data": [], "nextCursor": None}
        absent = codex_queue.RPCError({"code": -32601, "message": "Method not found"})
        invalid_id = codex_queue.RPCError(
            {"code": -32600, "message": "invalid thread id: invalid UUID"}
        )
        connection.rpc.side_effect = [empty, absent, empty, invalid_id]
        with self.assertRaises(codex_queue.QueueUnavailable):
            codex_queue.check_queue(connection, recipient)
        codex_queue.check_queue(connection, recipient)
        self.assertEqual(connection.rpc.call_args.args[1]["input"], [])
        self.assertNotEqual(connection.rpc.call_args.args[1]["threadId"], "original")

    def test_queue_rejection_proves_no_submission_but_lost_reply_does_not(self):
        connection = Mock()
        with (
            patch.object(
                codex_queue, "app_server", return_value=nullcontext((connection, {}))
            ),
            patch.object(codex_queue, "thread", return_value="original"),
        ):
            for code, message in (
                (-32601, "Method not found"),
                (-32600, "user message queue is unavailable"),
            ):
                connection.rpc.side_effect = codex_queue.RPCError(
                    {"code": code, "message": message}
                )
                with self.assertRaises(codex_queue.QueueUnavailable):
                    codex_queue.enqueue("codex", {}, "locator")
            connection.rpc.side_effect = TimeoutError("reply lost")
            with self.assertRaises(TimeoutError):
                codex_queue.enqueue("codex", {}, "locator")

    def test_lost_queue_receipt_or_non_queue_turn_cannot_handle_locator(self):
        locator = "locator"
        turn = {"id": "turn", "first_input": transport.input_digest(locator)}
        lease = LEASE | {"native_journal": {}}
        record = {"baseline": "old-turn", "phase": "admitted"}
        with (
            patch.object(transport, "bound_journal", return_value=[turn]),
            patch.object(codex_queue, "verify_input") as verify,
        ):
            with self.assertRaisesRegex(LbError, "receipt"):
                wake.read_tui_queue("codex", lease, record, locator)
            record["transport"] = {
                "state": "submitted",
                "queue_id": "durable-admission",
                "client_id_sha256": "a" * 64,
            }
            with self.assertRaisesRegex(LbError, "unique active"):
                wake.read_tui_queue("codex", lease, record, locator)
            turn["trigger"] = "queue"
            turn["client_id_sha256"] = "b" * 64
            with self.assertRaisesRegex(LbError, "unique active"):
                wake.read_tui_queue("codex", lease, record, locator)
            verify.assert_not_called()
            turn["client_id_sha256"] = "a" * 64
            self.assertEqual(
                wake.read_tui_queue("codex", lease, record, locator), "turn"
            )
            verify.assert_called_once()

    def test_orca_public_tool_rows_do_not_count_as_messages(self):
        session = "orca_session_id:exact-chat"
        tool = {"kind": "tool", "name": "shell", "state": "done"}
        snapshot = orca.transcript_snapshot(
            {
                "orcaSessionId": session,
                "limited": False,
                "state": "working",
                "source": "chat",
                "entries": [
                    {"kind": "message", "role": "user", "text": "Register"},
                    tool,
                ],
            },
            session,
        )
        self.assertEqual(snapshot["entries"][1], tool)
        self.assertEqual(wake.orca_claim.preparation_prefix(snapshot)["count"], 1)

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
                {
                    "status": "accepted",
                    "receipt": {"requestId": "id-1", "orcaSessionId": "chat"},
                },
                {
                    "requestId": "id-1",
                    "orcaSessionId": "chat",
                    "status": "done",
                    "turn": "own",
                    "outcome": "success",
                },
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
            self.assertTrue(task["first_input_text_only"])
            rows[-1]["payload"]["content"].append({"type": "input_image"})
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            mixed, _ = transport.codex_journal(session, "/example/run", temporary)
            self.assertFalse(mixed["first_input_text_only"])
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
            patch.object(wake, "verify_grant"),
            patch.object(wake, "ready", return_value=("codex", None)),
            patch.object(
                wake.adapter, "queue", side_effect=subprocess.TimeoutExpired("codex", 1)
            ) as queue,
        ):
            wake.send(object(), 12)
            self.assertEqual(state["events"][0]["notification"]["state"], "unknown")
            state["inbox"]["generation"] = 13
            wake.send(object(), 13)
            queue.assert_called_once()

    def test_unverified_workspace_boundary_leaves_events_unoffered(self):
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
            patch.object(wake, "verify_grant"),
            patch.object(
                wake,
                "ready",
                side_effect=LbError("workspace ownership unverified", EXIT_REFUSED),
            ),
            patch.object(wake.adapter, "queue") as queue,
        ):
            wake.send(object(), 12)
        self.assertEqual(
            state["inbox"]["wake_blocked"], "workspace ownership unverified"
        )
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
            patch.object(wake, "verify_grant"),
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


class SameAccountAdmissionTests(unittest.TestCase):
    def test_tui_can_arm_during_registered_original_turn_without_fresh_signature(self):
        authority = {"run_id": "run", "coordinator": {"term": 5}}
        proposal = LEASE | {
            "revision": 7,
            "authority": authority,
            "build": "build",
            "baseline": "open-turn",
        }
        doc = SimpleNamespace(root=Path("/example/run"))
        with (
            patch.object(wake.async_monitoring, "run_scope", return_value={}),
            patch.object(wake.async_monitoring, "scope", return_value=authority),
            patch.object(
                wake.async_monitoring,
                "cli_identity",
                return_value=SimpleNamespace(implementation="build"),
            ),
            patch.object(wake, "authenticate") as auth,
            patch.object(wake, "exclusive_tui"),
            patch.object(wake, "ready") as completed_turn,
        ):
            grant = wake.authorize(
                doc,
                {"revision": 7, "targets": [], "wake_registration": proposal},
                "tui-queue",
                None,
            )
        self.assertEqual(grant["registration"], proposal)
        auth.assert_called_once_with(proposal, doc.root, same_caller=True)
        completed_turn.assert_not_called()

    def test_same_account_uses_live_topology_not_console_owner(self):
        tty = {"workspace_id": "w1", "pane_id": "w1:p1", "server": "default"}
        worker = {
            "binding": {
                "workspace_id": "w1",
                "pane_id": "w1:p2",
                "server": "default",
                "machine": "local",
            }
        }
        panes = [
            {"workspace_id": "w1", "pane_id": "w1:p1"},
            {"workspace_id": "w1", "pane_id": "w1:p2"},
            {"workspace_id": "w3", "pane_id": "w3:p9"},
        ]
        with (
            patch.object(
                wake.captain_handoff, "snapshot", return_value={"panes": panes}
            ),
        ):
            wake.exclusive_tui(tty, [worker])
            panes.append({"workspace_id": "w1", "pane_id": "w1:p3"})
            with self.assertRaisesRegex(LbError, "unbound panes"):
                wake.exclusive_tui(tty, [worker])

    def test_orca_registration_cannot_replace_prearmed_chat_or_run_term(self):
        grant = {
            "channel": "orca-mail",
            "recipient": {"session_id": "orca_session_id:bound"},
        }
        authority = {"run_id": "run", "coordinator": {"term": 2}}
        current = {"inbox": {"state": "ready", "scope": authority, "wake": grant}}
        self.assertIs(
            wake.require_enrollment(
                current, "orca-mail", grant["recipient"], authority
            ),
            grant,
        )
        with self.assertRaisesRegex(LbError, "exact pre-armed"):
            wake.require_enrollment(
                current, "orca-mail", {"session_id": "orca_session_id:other"}, authority
            )
        with self.assertRaisesRegex(LbError, "exact pre-armed"):
            wake.require_enrollment(current, "orca-chat", grant["recipient"], authority)
        with self.assertRaisesRegex(LbError, "exact pre-armed"):
            wake.require_enrollment(
                current,
                "orca-mail",
                grant["recipient"],
                authority | {"coordinator": {"term": 3}},
            )

    def test_workspace_reservation_is_shared_across_native_channels(self):
        recipient = {
            "runtime_locator": {
                "environment": "local",
                "runtime_id": "runtime",
                "worktree_id": "worktree",
            }
        }
        with (
            patch.object(
                wake.captain_handoff, "authority", return_value=Path("/example/private")
            ),
            patch.object(wake.captain_handoff, "lock") as lock,
        ):
            wake.workspace_lock({"channel": "orca-mail", "recipient": recipient})
            wake.workspace_lock({"channel": "orca-chat", "recipient": recipient})
        self.assertEqual(lock.call_args_list[0], lock.call_args_list[1])


class ReviewWakeTests(unittest.TestCase):
    def test_chat_marker_must_complete_in_its_own_pinned_codex_turn(self):
        recipient = {"session_id": "orca_session_id:chat"}
        user = {"kind": "message", "role": "user", "text": "Register"}
        snapshot = {
            "session_id": recipient["session_id"],
            "state": "done",
            "source": "chat",
            "entries": [user],
        }
        lease = LEASE | {
            "channel": "orca-chat",
            "recipient": recipient,
            "native_journal": {"pinned": True},
            "challenge_until": "2090-01-01T00:00:00Z",
            "baseline": wake.orca_claim.prefix(snapshot) | {"native_turn": "original"},
        }
        note = wake.marker(lease)
        snapshot["entries"].extend(
            [
                {"kind": "tool", "name": "shell", "state": "done"},
                {"kind": "message", "role": "assistant", "text": note},
            ]
        )
        with (
            patch.object(wake, "authenticate", return_value="orca"),
            patch.object(wake, "exclusive_orca"),
            patch.object(wake.orca, "transcript", return_value=snapshot),
            patch.object(
                transport,
                "bound_journal",
                side_effect=[
                    (None, {"id": "foreign", "completed": True, "final": note}),
                    (None, {"id": "original", "completed": True, "final": note}),
                ],
            ),
        ):
            with self.assertRaisesRegex(LbError, "own marker"):
                wake.ready(lease, Mock(), [], opening=True)
            self.assertEqual(
                wake.ready(lease, Mock(), [], opening=True)[1]["native_turn"],
                "original",
            )

    def test_tui_copied_locator_does_not_claim_queue_provenance(self):
        record = {"id": "notice", "lead": "first"}
        locator = wake.location(LEASE, record["lead"], record["id"])
        active = {"id": "interactive", "inputs": {transport.input_digest(locator)}}
        with (
            patch.object(wake, "authenticate", return_value="codex"),
            patch.object(transport, "codex_journal", return_value=(active, None)),
            self.assertRaisesRegex(LbError, "origin of this journal input"),
        ):
            wake.read_notice(Mock(), LEASE, record)

    def test_trusted_local_tui_claim_requires_one_admitted_matching_active_turn(self):
        lease = LEASE | {"trusted_local": True, "native_journal": {"pinned": True}}
        record = {
            "id": "notice",
            "lead": "first",
            "phase": "admitted",
            "baseline": "baseline",
            "transport": {"state": "unknown", "exit": 0, "warning": True},
        }
        message = wake.location(lease, record["lead"], record["id"])
        turn = {
            "id": "returning",
            "first_input": transport.input_digest(message),
            "first_input_text_only": True,
        }
        with (
            patch.object(wake, "authenticate", return_value="codex"),
            patch.object(transport, "bound_journal", return_value=[turn]) as journal,
        ):
            self.assertTrue(wake.attributable_route(lease))
            self.assertEqual(wake.read_notice(Mock(), lease, record), "returning")
            journal.assert_called_once_with(
                lease["native_journal"], after="baseline", message=message
            )
            for matches in (
                [],
                [turn, turn],
                [turn | {"completed": True}],
                [
                    turn | {"first_input_text_only": False},
                    turn | {"first_input": "unrelated"},
                ],
            ):
                with self.subTest(matches=matches), self.assertRaises(LbError):
                    journal.return_value = matches
                    wake.read_notice(Mock(), lease, record)
            for update in (
                {"phase": "revoked_before_call"},
                {"transport": {"exit": 1}},
            ):
                with self.subTest(update=update):
                    with self.assertRaisesRegex(LbError, "submission is unconfirmed"):
                        wake.read_notice(Mock(), lease, record | update)

    def test_direct_acceptance_attributes_only_unique_completed_original_turn(self):
        state = value()
        lease = LEASE | {"channel": "orca-chat", "native_journal": {"pinned": True}}
        holder = state["inbox"]
        holder["wake"]["registration"] = lease
        public_chat = {"source": "chat", "entries": []}
        baseline = wake.orca_claim.prefix(public_chat) | {"native_turn": "baseline"}
        notice, message = wake.propose(state, 12, baseline, {"first"})
        public_chat["entries"].append(
            {"role": "user", "kind": "message", "text": message}
        )
        lead = state["events"][0]
        note = lead["notification"]
        note.update(
            state="read",
            turn="observed-turn",
            transport={"request_id": "request"},
            pending_action={
                "id": "handled-1",
                "action": "defer",
                "at": "2020-01-01T00:00:00Z",
                "monotonic_ns": 123,
                "processing_revision": wake.processing_revision(lead),
                "payload": {"reason": "review", "responsible_party": "Captain"},
            },
        )
        matching = {
            "id": "observed-turn",
            "completed": True,
            "first_input": transport.input_digest(message),
        }

        def commit(doc, token, mutate, **options):
            mutate(state)
            return state, "current"

        with (
            patch.object(wake, "verify_grant"),
            patch.object(wake, "authenticate", return_value="orca"),
            patch.object(wake.orca, "transcript", return_value=public_chat),
            patch.object(
                transport,
                "wait_direct",
                return_value={"status": "done", "turn": "own", "outcome": "success"},
            ),
            patch.object(
                transport,
                "bound_journal",
                side_effect=[[matching, matching | {"id": "copy"}], [matching]],
            ),
            patch.object(
                wake.async_monitoring, "snapshot", return_value=(state, "current")
            ),
            patch.object(wake.observation, "action_lock", return_value=nullcontext()),
            patch.object(wake.observation, "_change", side_effect=commit),
        ):
            self.assertFalse(wake.reconcile_direct(Mock(), holder, lease, lead))
            self.assertEqual(lead["handling"], "pending")
            self.assertTrue(wake.reconcile_direct(Mock(), holder, lease, lead))
            note.pop("native_turn_proven")
            note.update(
                state="read",
                pending_action={
                    "id": "old",
                    "action": "resolve",
                    "processing_revision": wake.processing_revision(lead),
                    "payload": {"assessment": "superseded decision"},
                    "at": "2020-01-01T00:00:00Z",
                    "monotonic_ns": 123,
                },
            )
            wake.observation.event_transition(
                state,
                "first",
                "newer",
                "defer",
                {
                    "reason": "later coordinator decision",
                    "responsible_party": "Captain",
                },
            )
            transport.bound_journal.side_effect = [[matching]]
            wake.reconcile_direct(Mock(), holder, lease, lead)
        self.assertEqual(lead["handling"], "deferred")
        self.assertEqual(note["action_conflict"], "event_changed_after_staging")
        self.assertEqual(len(lead["history"]), 2)
        self.assertEqual(
            lead["conclusion"]["payload"]["reason"], "later coordinator decision"
        )
        self.assertEqual(note["first_action"]["monotonic_ns"], 123)
        self.assertEqual(lead["history"][0]["wake_attempt"], notice)

    def test_pre_submit_refusal_can_reoffer_without_losing_the_original_intent(self):
        state = value()
        first, _ = wake.propose(state, 12, None, {"first"})
        state["events"][0]["notification"]["state"] = "not_submitted"
        second, _ = wake.propose(state, 12, None, {"first"})
        self.assertNotEqual(first, second)
        self.assertEqual(state["events"][0]["notification_history"][0]["id"], first)
        self.assertIsNone(wake.propose(state, 12, None, {"first"}))

    def test_gap_fences_bound_target_without_offering_the_gap(self):
        state = value()
        state["events"].append(event("gap", "herdr_subscription"))
        state["events"][-1]["observation"]["kind"] = "observation_gap"
        other = {"session_id": "other"}
        state["targets"].append({"binding": other})
        state["events"].append(event("other"))
        state["events"][-1]["observation"]["binding"] = other
        self.assertEqual([row["id"] for row in wake.eligible_events(state)], ["other"])

    def test_matching_cwd_candidate_cannot_take_the_chat_lease(self):
        grant = {
            "channel": "orca-mail",
            "registration": None,
            "recipient": {},
            "cli": {"coordinator": True},
        }
        original = LEASE | {
            "id": "original",
            "peer": {"pid": 2},
            "cli": {},
            "challenge_until": "2090-01-01T00:00:00Z",
        }
        foreign = original | {"id": "foreign", "peer": {"pid": 1}}
        with patch.object(wake.orca_peer, "live_anchor", return_value=True):
            wake.stage_candidate(grant, original)
            wake.stage_candidate(grant, foreign)
        self.assertIsNone(grant["registration"])
        holder = {"wake": grant}
        transcript = {
            "state": "done",
            "entries": [{"role": "assistant", "text": wake.marker(original)}],
        }
        with (
            patch.object(
                wake.adapter, "verify_executable", return_value="orca"
            ) as pinned,
            patch.object(wake.orca, "transcript", return_value=transcript),
            patch.object(wake, "verify_grant"),
            patch.object(wake, "ready", return_value=("orca", {})) as ready,
        ):
            registration, _, _ = wake.check_channel(Mock(), holder, [])
            self.assertEqual(registration, original)
            pinned.assert_called_once_with({"coordinator": True})
            self.assertTrue(ready.call_args.kwargs["opening"])
            transcript["entries"].append({"role": "user", "text": wake.marker(foreign)})
            with self.assertRaisesRegex(LbError, "no completed registration challenge"):
                wake.check_channel(Mock(), holder, [])
            ready.assert_called_once()

    def test_orca_mail_requires_exact_mailbox_and_message_id_in_native_input(self):
        binding = {
            "runtime_locator": {"recipient": {"address": "orca_session_id:chat"}}
        }
        mail = {
            "id": "message-1",
            "from_handle": "term_sender",
            "to_handle": "orca_session_id:chat",
            "body": "locator",
        }
        with patch.object(
            transport, "exact_request", return_value={"messages": [mail]}
        ):
            with self.assertRaisesRegex(LbError, "mail-to-turn"):
                transport.mail_input(
                    "orca",
                    binding,
                    "term_sender",
                    "message-1",
                    {"text": "Mail ID: message-1\nlocator"},
                    "locator",
                )
            for sender, known, text in (
                ("term_other", "message-1", "Mail ID: message-1\nlocator"),
                ("term_sender", "message-2", "Mail ID: message-1\nlocator"),
                ("term_sender", "message-1", "locator"),
            ):
                with (
                    self.subTest(sender=sender, known=known, text=text),
                    self.assertRaises(LbError),
                ):
                    transport.mail_input(
                        "orca", binding, sender, known, {"text": text}, "locator"
                    )


class WakeAdmissionFenceTests(unittest.TestCase):
    def test_submission_only_never_creates_an_automatic_intent(self):
        state = value()
        state["inbox"]["wake"].pop("submission_probe")

        def change(doc, expected, update, **options):
            update(state)
            return state, "current"

        with (
            patch.object(
                wake.async_monitoring, "snapshot", return_value=(state, "current")
            ),
            patch.object(wake.async_monitoring, "run_scope"),
            patch.object(wake.async_monitoring, "require_scope"),
            patch.object(wake, "require_event_operation"),
            patch.object(
                wake.run_ownership, "transport_fence", return_value=nullcontext()
            ),
            patch.object(wake.observation, "_change", side_effect=change),
            patch.object(wake, "check_channel", return_value=(LEASE, "codex", "turn")),
            patch.object(wake.adapter, "queue") as queue,
        ):
            wake.send(Mock(), 12)
        queue.assert_not_called()
        self.assertFalse(any("notification" in row for row in state["events"]))

    def test_target_gap_after_intent_durability_blocks_final_gate(self):
        state = value()

        def change(doc, expected, update, **options):
            update(state)
            if update.__name__ == "admit_invocation":
                gap = event("new-gap", "herdr_subscription")
                gap["observation"]["kind"] = "observation_gap"
                gap["handling"] = "resolved"
                state["events"].append(gap)
            return state, "current"

        with (
            patch.object(
                wake.async_monitoring, "snapshot", return_value=(state, "current")
            ),
            patch.object(wake.async_monitoring, "run_scope"),
            patch.object(wake.async_monitoring, "require_scope"),
            patch.object(wake, "require_event_operation"),
            patch.object(
                wake.run_ownership, "transport_fence", return_value=nullcontext()
            ),
            patch.object(wake.observation, "_change", side_effect=change),
            patch.object(wake, "check_channel", return_value=(LEASE, "codex", "turn")),
            patch.object(wake, "ready", return_value=("codex", "turn")),
            patch.object(wake.adapter, "queue") as queue,
        ):
            wake.send(Mock(), 12, fence=(threading.Lock(), threading.Event()))
        queue.assert_not_called()
        self.assertEqual(state["events"][0]["notification"]["state"], "not_submitted")

    def test_fault_during_durable_admission_leaves_notice_known_unsent(self):
        self.check_revocation(target_only=False)

    def test_target_failure_precedes_gap_publication(self):
        self.check_revocation(target_only=True)

    def check_revocation(self, target_only):
        failed = []
        state = value()
        gate = threading.Lock()
        revoked = threading.Event()

        def change(doc, expected, update, **options):
            update(state)
            if update.__name__ == "admit_invocation":
                with gate:
                    if target_only:
                        failed.append(state["events"][0]["observation"]["binding"])
                    else:
                        revoked.set()
            return state, "current"

        with (
            patch.object(
                wake.async_monitoring, "snapshot", return_value=(state, "current")
            ),
            patch.object(wake.async_monitoring, "run_scope"),
            patch.object(wake.async_monitoring, "require_scope"),
            patch.object(wake, "require_event_operation"),
            patch.object(
                wake.run_ownership, "transport_fence", return_value=nullcontext()
            ),
            patch.object(wake.observation, "_change", side_effect=change),
            patch.object(
                wake, "check_channel", return_value=(LEASE, "codex", "native-turn")
            ),
            patch.object(wake, "ready", return_value=("codex", "native-turn")),
            patch.object(wake.adapter, "queue") as queue,
        ):
            wake.send(Mock(), 12, fence=(gate, revoked, failed))
        queue.assert_not_called()
        self.assertEqual(state["events"][0]["notification"]["state"], "not_submitted")

    def test_revocation_during_native_probe_prevents_any_intent_or_host_call(self):
        state = value()

        def probe(*args, **options):
            state["inbox"]["state"] = "stopping"
            return LEASE, "codex", "native-turn"

        def change(doc, expected, update, **options):
            update(state)
            return state, "current"

        with (
            patch.object(
                wake.async_monitoring, "snapshot", return_value=(state, "current")
            ),
            patch.object(wake.async_monitoring, "run_scope"),
            patch.object(wake.async_monitoring, "require_scope"),
            patch.object(
                wake.run_ownership, "transport_fence", return_value=nullcontext()
            ),
            patch.object(wake.observation, "_change", side_effect=change),
            patch.object(wake, "check_channel", side_effect=probe),
            patch.object(wake.adapter, "queue") as queue,
        ):
            wake.send(Mock(), 12)
        queue.assert_not_called()
        self.assertFalse(any("notification" in row for row in state["events"]))
