"""Single-operation local Orca-to-Herdr bridge with native caller proof."""

import json
import os
import socket
import struct
import sys
import tempfile
import time
import uuid
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from threading import Event, Lock, Thread

from logbook_cli import unified
from logbook_cli.adapters import orca
from logbook_cli.document import EXIT_REFUSED, LbError, safe_path
from logbook_cli.repository import read_document, require_synced
from logbook_cli.services import (
    captain_handoff,
    herdr_pickup,
    orca_claim,
    orca_delivery,
    orca_ownership,
    orca_peer,
    orca_resume,
    readiness,
    run_ownership,
    task_coordination,
    transport,
)

ACTIONS = ("prepare", "authorize", "inspect", "send", "status", "wait", "stop")


def refuse(message):
    raise LbError(message, EXIT_REFUSED)


class Bridge:
    def __init__(self, root, log, task_id, binding_id, token, payload):
        if (
            not isinstance(payload, dict)
            or set(payload) != {"orca_caller", "operation_id", "message_file"}
            or any(not isinstance(payload[k], str) or not payload[k] for k in ("operation_id", "message_file"))
        ):
            refuse("Bridge grant requires orca_caller, operation_id and message_file")
        self.root, self.log = root, log
        self.task_id, self.binding_id = task_id, binding_id
        self.native = run_ownership.caller()
        self.doc, _ = require_synced(root, log, task_id)
        _, run = unified.locate(self.doc.root, self.doc.path, required=True)
        run_ownership.require_coordinator(run)
        if unified.section_token(run, "execution") != token:
            refuse("execution version conflict; reread Run")
        self.identity = run["identity"]
        self.coordinator = run_ownership.view(run["execution"])["current"]
        self.binding = self.target(run)
        if (
            self.binding["machine"] != "local"
            or self.binding["runtime_locator"]["server"] != self.native["server"]
        ):
            refuse("Bridge requires a local target on the authorized Herdr caller's server")
        self.operation_id = payload["operation_id"]
        if self.operation_id in run["execution"]["operations"]:
            refuse("Bridge requires an unused operation ID")
        self.previous_operations = {
            key for key, op in run["execution"]["operations"].items()
            if op["request"].get("binding_id") == self.binding_id
            and op["request"].get("task_id") == self.task_id
        }
        self.message = str(safe_path(self.doc.root, payload["message_file"], field="message_file"))
        self.digest = herdr_pickup.instruction_digest(self.doc.root, Path(self.message))
        self.orca_caller = payload["orca_caller"]
        if (
            not isinstance(self.orca_caller, dict)
            or set(self.orca_caller) != {"adapter", "machine", "session_id", "runtime_locator", "work_context"}
            or not isinstance(self.orca_caller["work_context"], dict)
            or "working_directory" not in self.orca_caller["work_context"]
            or not isinstance(self.orca_caller["runtime_locator"], dict)
            or not isinstance(self.orca_caller["session_id"], str)
            or not isinstance(self.orca_caller["work_context"]["working_directory"], str)
            or self.orca_caller["adapter"] != "orca"
        ):
            refuse("Bridge requires an Orca caller descriptor from lb agent orca find")
        self.executable = orca.configured_executable(self.doc.root)
        orca.inspect(self.orca_caller, self.executable)
        self.pending = {}
        self.pending_lock = Lock()
        self.resume_state = "pending"
        self.authorized = None
        self.stopped = False

    def target(self, run):
        binding = orca_ownership.active_binding(run["execution"], self.task_id)
        if not binding or binding["id"] != self.binding_id or binding.get("adapter", "herdr") != "herdr":
            refuse("Bridge requires the exact current Herdr binding")
        return binding

    def scope(self):
        if run_ownership.caller() != self.native:
            refuse("Herdr bridge opener identity changed")
        doc, _ = require_synced(self.root, self.log, self.task_id)
        _, run = unified.locate(doc.root, doc.path, required=True)
        run_ownership.require_coordinator(run)
        if (
            run["identity"] != self.identity or self.target(run) != self.binding
            or run_ownership.view(run["execution"])["current"] != self.coordinator
            or any(
                key != self.operation_id and key not in self.previous_operations
                and operation["request"].get("binding_id") == self.binding_id
                and operation["request"].get("task_id") == self.task_id
                for key, operation in run["execution"]["operations"].items()
            )
        ):
            refuse("Bridge Run, coordinator or Task binding changed")
        return doc, run

    def peer(self, pid, stored=None):
        orca.inspect(self.orca_caller, self.executable)
        anchor = stored["pid"] if stored is not None else orca_peer.auto_anchor(
            orca.native_agent(self.orca_caller, self.executable), caller=pid,
        )
        proof = orca_peer.process_anchor(anchor, caller=pid)
        if stored is not None and proof != stored:
            refuse("Orca bridge process anchor changed")
        return proof

    def request(self, pid, req):
        if not isinstance(req, dict) or not isinstance(req.get("action"), str):
            refuse("Invalid bridge request")
        action = req["action"]
        expected = {"action", "challenge"} if action == "authorize" else {"action"}
        if action not in ACTIONS or set(req) != expected:
            refuse("Unsupported bridge request")
        if action == "prepare":
            if self.authorized is not None:
                refuse("Bridge already has an authorized caller")
            self.scope()
            peer = self.peer(pid)
            snapshot = orca.transcript(self.orca_caller, self.executable)
            challenge = token_urlsafe(32)
            marker = "lb-herdr-bridge " + challenge
            baseline = orca_claim.preparation_prefix(snapshot)
            digest = sha256(marker.encode()).hexdigest()
            with self.pending_lock:
                if len(self.pending) >= 16:
                    refuse("Bridge preparation capacity reached")
                self.pending[digest] = (peer, baseline)
            return {"challenge": challenge, "assistant_reply": marker}
        if action == "authorize":
            if self.authorized is not None or not isinstance(req["challenge"], str):
                refuse("Bridge requires a fresh preparation")
            self.scope()
            marker = "lb-herdr-bridge " + req["challenge"]
            prepared = self.pending.get(sha256(marker.encode()).hexdigest())
            if prepared is None:
                refuse("Bridge challenge did not match")
            peer, baseline = prepared
            self.peer(pid, peer)
            orca_claim.require_reply(
                orca.transcript(self.orca_caller, self.executable), baseline,
                self.orca_caller["session_id"], marker,
            )
            self.peer(pid, peer)
            with self.pending_lock:
                self.authorized = peer
                self.pending.clear()
            return {"authorized": True}
        if self.authorized is None:
            refuse("Bridge caller must prove control of the authorized Orca session")
        self.peer(pid, self.authorized)
        if action == "stop":
            self.stopped = True
            return {"stopped": True}
        return self.operate(action)

    def operate(self, action):
        if action in {"inspect", "send"}:
            with captain_handoff.admission(track_delivery=action == "send"):
                _, run = self.scope()
                view = task_coordination.inspect(self.root, self.log, self.task_id, self.binding_id)
                if action == "inspect":
                    self.scope()
                    return view | {"observation": {
                        key: value for key, value in view["observation"].items() if key != "pane_output"
                    }}
                if self.operation_id not in run["execution"]["operations"]:
                    _, agent = captain_handoff.live_agent(
                        self.native["server"], self.binding["runtime_locator"]["pane_id"],
                    )
                    if agent["runtime"] != "codex" or agent["session_id"] != self.binding["session_id"]:
                        refuse("Bridge target does not have the required native Codex identity")
                    herdr_pickup.probe(self.binding)
                result = transport.send_task(
                    self.root, self.log, self.task_id, self.binding_id, self.operation_id,
                    unified.section_token(run, "execution"), self.binding["session_id"],
                    view["observation"]["observation_token"], self.message,
                    message_sha256=self.digest, bridge_delivery=True,
                )
                if result.code:
                    refuse("Herdr send requires reconciliation; read bridge status")
                return public_result(result.value)
        doc, run = self.scope()
        ex = run["execution"]
        facts = [fact for fact in ex["facts"] if fact.get("operation_id") == self.operation_id]
        recorded = task_coordination.show_snapshot(doc, run, self.task_id).get("results", [])
        started = any(
            fact["kind"] == "business-action" and fact["outcome"] == "started" for fact in facts
        )
        results = []
        if started:
            for result in recorded:
                provenance = result.get("provenance") or {}
                source = provenance.get("source") or {}
                evidence = provenance.get("native_evidence") or {}
                if (
                    evidence.get("result_sha256") and evidence.get("reply_sha256")
                    and source.get("binding_id") == self.binding_id
                    and source.get("operation_id") == self.operation_id
                    and source.get("assignment_revision") == self.binding["assignment_revision"]
                    and source.get("event_id")
                ):
                    results.append(result)
        return {
            "operation": public_operation(ex["operations"].get(self.operation_id)),
            "facts": facts, "results_for_binding": results, "resume_state": self.resume_state,
        }


def public_operation(operation):
    if operation is None:
        return None
    value = {key: value for key, value in operation.items() if key != "herdr_pickup"}
    if "request" in operation and herdr_pickup.revoked(operation):
        value["pickup_status"] = "revoked"
    return value


def public_result(value):
    if "operation" not in value:
        return value
    return {**value, "operation": public_operation(value["operation"])}


def resume_once(bridge, directory, stop, deadline):
    """Wake only for a completed challenge, at most once per running grant."""
    with bridge.pending_lock:
        if bridge.authorized is not None or bridge.resume_state != "pending":
            return True
        pending = list(bridge.pending.items())
    if not pending:
        return False
    try:
        bridge.scope()
        binding = bridge.orca_caller
        snapshot = orca.transcript(binding, bridge.executable)
        for digest, (peer, baseline) in pending:
            ticket = {"kind": "started", "prepared": {"baseline": baseline}, "reply_sha256": digest}
            if not orca_peer.live_anchor(peer) or not orca_resume.matching_reply(
                snapshot, ticket, binding["session_id"],
            ):
                continue
            orca.inspect(binding, bridge.executable)
            bridge.scope()
            if not orca_peer.live_anchor(peer):
                continue
            with bridge.pending_lock:
                if (
                    stop.is_set() or time.monotonic() >= deadline or bridge.authorized is not None
                    or bridge.resume_state != "pending" or bridge.pending.get(digest) != (peer, baseline)
                ):
                    return True
                delivery = directory / "resume"
                delivery.mkdir(mode=0o700)
                bridge.resume_state = "unknown"
            captain_handoff.sync_registry(directory)
            orca.notification(
                bridge.executable, binding, "bridge-resume", delivery,
                lambda origin: captain_handoff.save(delivery, origin, "origin"),
                resume="bridge",
            )
            origin = json.loads(captain_handoff.trusted_file(delivery / "origin"))
            receipt = orca.notification_receipt("bridge-resume", delivery, origin)
            captain_handoff.save(delivery, receipt, "submitted")
            bridge.resume_state = "submitted"
            return True
    except (LbError, OSError, KeyError, TypeError, ValueError):
        # No attempt is retried after an intent exists, even if its receipt is lost.
        return bridge.resume_state != "pending"
    return False


def watch(bridge, directory, stop, deadline):
    while not stop.is_set() and time.monotonic() < deadline:
        if resume_once(bridge, directory, stop, deadline):
            return
        stop.wait(0.5)


def require_unexpired(deadline):
    if time.monotonic() >= deadline:
        refuse("Bridge grant expired")


def reserve_target(base, key, bridge):
    name = f"herdr-bridge-target-{key}.json"
    try:
        previous = json.loads(captain_handoff.trusted_file(base / name))
    except FileNotFoundError:
        previous = None
    if previous is not None:
        doc = read_document(previous["root"], previous["log"], load_dependencies=False)
        _, run = unified.locate(doc.root, doc.path, required=True)
        if (
            run["identity"] != previous["identity"]
            or readiness.unsettled_herdr_pickup(run["execution"], previous["task_id"])
        ):
            refuse("Previous Herdr bridge Run has an unsettled pickup")
    captain_handoff.save(base, {
        "root": str(bridge.doc.root), "log": str(bridge.doc.path),
        "identity": bridge.identity, "task_id": bridge.task_id,
    }, name)


def serve(bridge, lifetime, ready):
    if sys.platform != "darwin" or not 1 <= lifetime <= 600:
        refuse("Bridge requires macOS and a lifetime of 1–600 seconds")
    base = captain_handoff.authority(create=True)
    key = unified.digest([bridge.native["machine_id"], bridge.binding["runtime_locator"]["server"],
                          bridge.binding["session_id"]])
    with (
        captain_handoff.lock(base, f"herdr-bridge-{key}.lock"),
        tempfile.TemporaryDirectory(prefix="lb-hb-", dir="/tmp") as directory,
        socket.socket(socket.AF_UNIX) as listener,
    ):
        reserve_target(base, key, bridge)
        endpoint = str(Path(directory) / "s")
        if len(os.fsencode(endpoint)) >= 104:
            refuse("Herdr bridge socket path exceeds the local Unix socket limit")
        listener.bind(endpoint)
        os.chmod(endpoint, 0o600)
        listener.listen()
        listener.settimeout(0.5)
        grant = str(uuid.uuid4())
        receipts = base / ("herdr-bridge-" + grant)
        receipts.mkdir(mode=0o700)
        captain_handoff.save(receipts, {
            "native": bridge.native, "root": str(bridge.doc.root), "log": str(bridge.doc.path),
            "identity": bridge.identity, "coordinator": bridge.coordinator,
        }, "scope")
        ready({"socket": endpoint, "lifetime": lifetime, "grant_id": grant})
        deadline = time.monotonic() + lifetime
        stop = Event()
        worker = Thread(target=watch, args=(bridge, receipts, stop, deadline))
        worker.start()
        try:
            while not bridge.stopped and time.monotonic() < deadline:
                try:
                    connection, _ = listener.accept()
                except TimeoutError:
                    continue
                with connection:
                    if time.monotonic() >= deadline:
                        break
                    connection.settimeout(3)
                    try:
                        pid = struct.unpack("i", connection.getsockopt(0, 2, 4))[0]
                        with connection.makefile("rb") as stream:
                            raw = stream.readline(8193)
                        if len(raw) > 8192 or not raw.endswith(b"\n"):
                            refuse("Invalid or oversized bridge request")
                        require_unexpired(deadline)
                        value = bridge.request(pid, json.loads(raw))
                        reply = {"ok": True, "value": value}
                    except LbError as exc:
                        reply = {"ok": False, "error": exc.message, "code": exc.code}
                    except (OSError, ValueError, KeyError, TypeError):
                        reply = {"ok": False, "error": "Bridge request or host evidence unavailable", "code": 4}
                    try:
                        connection.sendall(json.dumps(reply).encode() + b"\n")
                    except OSError:
                        pass
        finally:
            stop.set()
            worker.join()


def client_request(endpoint, action, challenge):
    request = {"action": action}
    if challenge is not None:
        request["challenge"] = challenge
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(180)
        connection.connect(endpoint)
        connection.sendall(json.dumps(request).encode() + b"\n")
        with connection.makefile("rb") as stream:
            try:
                reply = json.loads(stream.readline())
            except ValueError as exc:
                raise LbError("Bridge response unavailable; inspect the original operation", EXIT_REFUSED) from exc
    if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
        refuse("Bridge response unavailable; inspect the original operation")
    if not reply["ok"]:
        raise LbError(reply["error"], reply["code"])
    return reply["value"]


def client(endpoint, action, challenge):
    if not os.path.isabs(endpoint) or len(os.fsencode(endpoint)) >= 104:
        refuse("Herdr bridge requires a valid absolute Unix socket path")
    if action != "wait":
        return client_request(endpoint, action, challenge)
    deadline = time.monotonic() + 8
    while True:
        value = client_request(endpoint, "wait", challenge)
        if (
            value["results_for_binding"]
            or (value.get("operation") or {}).get("pickup_status") == "revoked"
            or time.monotonic() >= deadline
        ):
            return value
        time.sleep(0.25)


def resume_status(grant):
    try:
        if str(uuid.UUID(grant)) != grant:
            raise ValueError
        directory = captain_handoff.authority() / ("herdr-bridge-" + grant)
        scope = json.loads(captain_handoff.trusted_file(directory / "scope"))
    except (OSError, ValueError) as exc:
        raise LbError("Herdr bridge receipt scope unavailable", EXIT_REFUSED) from exc
    if run_ownership.caller() != scope["native"]:
        refuse("Herdr bridge receipt requires its original managed opener")
    doc = read_document(scope["root"], scope["log"], load_dependencies=False)
    _, run = unified.locate(doc.root, doc.path, required=True)
    run_ownership.require_coordinator(run)
    if (
        run["identity"] != scope["identity"]
        or run_ownership.view(run["execution"])["current"] != scope["coordinator"]
    ):
        refuse("Herdr bridge receipt Run or coordinator changed")
    delivery = directory / "resume"
    if not delivery.is_dir():
        return {"state": "pending"}
    return orca_delivery.read_resume_receipt(delivery, "bridge-resume")
