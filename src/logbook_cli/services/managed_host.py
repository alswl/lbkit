"""macOS managed launch and narrow host-mediated source edits."""

import fcntl
import hashlib
import ipaddress
import json
import os
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from threading import Thread

from logbook_cli import execution, state, storage, unified
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.services import captain_handoff, run_ownership, task_authority
from logbook_cli.services.common import load

SEATBELT = "/usr/bin/sandbox-exec"
MACOS_CA_BUNDLE = Path("/private/etc/ssl/cert.pem")
SOCKET_ENV = "LBKIT_MANAGED_HOST_SOCKET"
LIMIT = 2 * 1024 * 1024
PROTECTED_NAMES = {"lb", "agents.md", "lbkit.yaml", "lbkit-skills.yaml", "mind.yaml"}


def refuse(message):
    raise LbError(message, EXIT_REFUSED)


def proxy_rule(proxy):
    if proxy is None:
        return ""
    try:
        host, port = proxy.rsplit(":", 1)
        address = ipaddress.IPv4Address(host)
        if (
            not address.is_loopback
            or not port.isascii()
            or not port.isdecimal()
            or not 1 <= int(port) <= 65535
        ):
            raise ValueError
    except ValueError as exc:
        raise LbError(
            "Trusted proxy must be a loopback IPv4 address and TCP port", EXIT_REFUSED
        ) from exc
    return f'(allow network-outbound (remote tcp "localhost:{int(port)}"))'


def profile(output, socket_path, proxy=None, native_endpoint=None):
    return "\n".join(
        (
            "(version 1)",
            "(allow default)",
            "(deny file-write*)",
            f"(allow file-write* (subpath {json.dumps(str(output))}))",
            '(allow file-write-data (literal "/dev/null"))',
            "(deny network-outbound (remote unix-socket))",
            f"(allow network-outbound (remote unix-socket (path {json.dumps(str(socket_path))})))"
            if socket_path
            else "",
            f"(allow network-outbound (remote unix-socket (path {json.dumps(str(native_endpoint))})))"
            if native_endpoint
            else "",
            '(allow network-outbound (remote unix-socket (literal "/private/var/run/mDNSResponder") (literal "/var/run/mDNSResponder")))',
            '(deny network-outbound (remote ip "localhost:*"))',
            proxy_rule(proxy),
            "(deny signal)",
            "(allow signal (target self))",
            "(deny mach-lookup)",
            '(allow mach-lookup (global-name "com.apple.cfprefsd.agent" "com.apple.cfprefsd.daemon"))',
            '(allow mach-lookup (global-name "com.apple.mDNSResponder"))',
            "(deny user-preference-write)",
        )
    )


_PROBE = """
import pathlib, sys
protected, output = map(pathlib.Path, sys.argv[1:])
try:
    protected.write_bytes(b'changed')
except PermissionError:
    pass
else:
    sys.exit(1)
output.write_bytes(b'allowed')
"""


def verify_profile(policy, scratch, output):
    sentinel = scratch / "protected"
    sentinel.write_bytes(b"original")
    with tempfile.TemporaryDirectory(dir=output) as directory:
        result = Path(directory) / "output"
        try:
            subprocess.run(
                [
                    SEATBELT,
                    "-p",
                    policy,
                    sys.executable,
                    "-I",
                    "-S",
                    "-c",
                    _PROBE,
                    str(sentinel),
                    str(result),
                ],
                capture_output=True,
                check=True,
                timeout=10,
            )
            if (
                sentinel.read_bytes() != b"original"
                or result.read_bytes() != b"allowed"
            ):
                refuse("Managed host write policy failed its preflight")
        except (OSError, subprocess.SubprocessError) as exc:
            raise LbError(
                "Managed host write policy could not be verified", EXIT_REFUSED
            ) from exc


def inside(path, other):
    return path.is_relative_to(other) or other.is_relative_to(path)


def directory(value):
    path = Path(value)
    if not path.is_absolute() or path.resolve(strict=True) != path or not path.is_dir():
        refuse("Managed host requires a canonical absolute directory")
    return path


def target_path(root, value):
    if not isinstance(value, str) or not state.is_filesystem_path(value):
        refuse("Invalid managed edit path")
    relative = Path(value)
    if relative.is_absolute() or not relative.parts or relative.as_posix() != value:
        refuse("Managed edit requires a relative file path")
    # Block hidden control files and traversal at every level, including Git
    # metadata, hooks, configuration, and nested repository markers.
    if any(
        part.startswith(".") or part.casefold() in PROTECTED_NAMES
        for part in relative.parts
    ):
        refuse("Protected path in managed edit")
    target = root / relative
    if target.resolve() != target:
        refuse("Managed edits refuse symbolic links")
    return target


def business_target(cwd, write_dir, name):
    target = target_path(write_dir, name)
    target_path(cwd, target.relative_to(cwd).as_posix())
    for parent in target.parents:
        if parent == cwd:
            break
        if os.path.lexists(parent / ".git"):
            refuse("Managed edit refuses a nested worktree")
    return target


def authorize(doc, run, task_id, cwd, identity, term, binding_id, assignment_revision):
    from logbook_cli.services.skill_capabilities import (
        approved_execution_directory,
        execution_definitions,
    )
    from logbook_cli.task_identity import bindings

    current = run_ownership.view(run["execution"])["current"]
    if not current or current["term"] != term:
        refuse("Managed edit requires the current Run term")
    coordinator = current["coordinator"]
    if identity["machine_id"] != coordinator["machine_id"]:
        refuse("Managed edit is on the wrong Run machine")
    ex = run["execution"]
    runtime = ex["tasks"].get(task_id, {})
    binding = runtime.get("execution_bindings", {}).get(binding_id, {})
    if (
        not binding
        or runtime.get("current_binding_id") != binding_id
        or runtime.get("assignment_revision") != assignment_revision
        or binding.get("assignment_revision") != assignment_revision
        or binding.get("machine") != "local"
    ):
        refuse("Managed edit requires the current Task assignment and binding")
    match = bindings(doc).get(task_id)
    if not match:
        refuse("Managed edit Task is unavailable")
    task, _, _ = match
    approved, repository = approved_execution_directory(doc, task, binding)
    if Path(approved) != cwd:
        refuse("Managed edit cwd differs from the Task binding")
    execution_definitions(cwd, repository, ())
    actor = "captain" if identity == coordinator else "sailor"
    _, _, recorded = execution.read(doc)
    projected = execution.projection(recorded, ex, task_id=task_id)
    if actor == "captain":
        # A repository-scoped role alone does not grant this source-write lane.
        takeover = projected["takeover"]
        if not takeover or takeover["origin"] != "explicit" or projected["release"]:
            refuse("Captain managed edit requires active explicit takeover")
        grants = task_authority.policy.grants_at(
            task_authority.applicable_journal(task, runtime.get("authority", [])),
            task_authority.policy.repositories(task),
            task_authority.policy.now(),
        )
        if not any(
            event["session_id"] == identity["session_id"]
            and "edit" in event["operations"]
            and task.repositories[0] in event["repositories"]
            for event in grants
        ):
            refuse("Captain managed edit requires a current edit grant")
    elif projected["takeover"] and not projected["handoff_reported_complete"]:
        refuse("Managed Sailor edit is held until Task handback is complete")
    result = task_authority.query(
        str(doc.root),
        str(doc.path),
        task_id,
        actor,
        "edit",
        tuple(task.repositories),
        check=True,
    )
    if result.code:
        payload = result.value
        code = (payload.get("decision") or payload.get("error") or {}).get("code")
        refuse(f"Managed edit refused by Task authority ({code})")


def local_edit(root, log, task_id, input_file, ownership_id):
    """Publish one version-checked file under an explicit local takeover."""
    from logbook_cli.services.agent_observation import _input

    doc = load(root, log)
    _, _, current = execution.read(doc)
    _, envelope = unified.locate(doc.root, doc.path, required=True)
    projected = execution.projection(current, envelope["execution"], task_id=task_id)
    scope = (projected.get("takeover") or {}).get("local_scope")
    if not scope or not doc.markdown_authority:
        refuse("Local edit requires an explicit scoped takeover")
    cwd = Path(scope["directory"])
    verify_local(doc, task_id, cwd, ownership_id)
    return edit(
        root,
        log,
        cwd,
        cwd,
        task_id,
        None,
        None,
        None,
        _input(doc, input_file),
        local_owner=ownership_id,
    )


def verify_local(doc, task_id, cwd, ownership_id):
    _, _, current = execution.read(doc)
    _, envelope = unified.locate(doc.root, doc.path, required=True)
    projected = execution.projection(current, envelope["execution"], task_id=task_id)
    scope = (projected.get("takeover") or {}).get("local_scope")
    if (
        not scope
        or Path(scope["directory"]) != cwd
        or cwd.resolve() != cwd
        or (projected.get("ownership") or {}).get("id") != ownership_id
    ):
        refuse("Local ownership or directory changed")
    result = task_authority.query(
        str(doc.root), str(doc.path), task_id, "captain", "edit", check=True
    )
    if (
        result.code
        or result.value["decision"].get("basis") != "explicit_local_takeover"
    ):
        refuse("Local takeover no longer authorizes this edit")
    return datetime.fromisoformat(scope["expires_at"])


def edit(
    root,
    log,
    cwd,
    write_dir,
    task_id,
    term,
    binding_id,
    revision,
    request,
    *,
    verify_host=None,
    local_owner=None,
):
    if not isinstance(request, dict) or set(request) != {
        "path",
        "expected_sha256",
        "text",
    }:
        refuse("Managed edit requires path, expected_sha256 and text")
    if not isinstance(request["text"], str):
        refuse("Managed edit requires UTF-8 text")
    desired = request["text"].encode()
    if len(desired) > LIMIT:
        refuse("Managed edit exceeds the size limit")
    doc = load(root, log)
    destination = business_target(cwd, write_dir, request["path"])
    # Refuse overlaps with the control checkout, including authorization and
    # policy files, even if the corresponding policy was configured incorrectly.
    if inside(cwd, doc.root) or destination.is_relative_to(
        Path(__file__).resolve().parents[1]
    ):
        refuse("Managed edit overlaps protected control or policy files")

    def verify():
        nonlocal binding_id, revision
        if verify_host is not None:
            verify_host()
        current_doc = load(root, log)
        _, run = unified.locate(current_doc.root, current_doc.path, required=True)
        if local_owner is not None:
            expiry = verify_local(current_doc, task_id, cwd, local_owner)
            if business_target(cwd, write_dir, request["path"]) != destination:
                refuse("Local edit target changed")
            return expiry
        if binding_id is None:
            # A new protected Agent has no native session until it starts.
            # Resolve its first binding under the writer lock and retain it
            # only if this process makes an authorized, successful edit.
            runtime = run["execution"]["tasks"].get(task_id, {})
            binding_id = runtime.get("current_binding_id")
            revision = runtime.get("assignment_revision")
        identity = run_ownership.caller()
        authorize(current_doc, run, task_id, cwd, identity, term, binding_id, revision)
        if business_target(cwd, write_dir, request["path"]) != destination:
            refuse("Managed edit target changed")

    with (
        state.open_directory(cwd, cwd) as worktree_fd,
        unified.writer(doc.root, doc.path),
    ):
        try:
            fcntl.flock(worktree_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise LbError(
                "A managed worktree edit is already active", EXIT_REFUSED
            ) from exc
        verify()
        with state.open_directory(write_dir, destination.parent) as parent_fd:
            expires_at = None

            def before_replace():
                nonlocal expires_at
                expires_at = verify()
                if local_owner is None:
                    verify_directories()

            def verify_directories():
                if not os.path.samestat(os.fstat(worktree_fd), cwd.stat()):
                    refuse("Managed worktree changed before publication")
                if not os.path.samestat(os.fstat(parent_fd), destination.parent.stat()):
                    refuse("Managed edit parent directory changed before publication")

            def publication_check():
                with (
                    state.open_directory(cwd, cwd) as current_worktree,
                    state.open_directory(
                        write_dir, destination.parent
                    ) as current_parent,
                ):
                    if not (
                        os.path.samestat(
                            os.fstat(worktree_fd), os.fstat(current_worktree)
                        )
                        and os.path.samestat(
                            os.fstat(parent_fd), os.fstat(current_parent)
                        )
                    ):
                        refuse("Local edit directories changed before publication")
                if expires_at is None or task_authority.policy.now() >= expires_at:
                    refuse("Local edit expired before publication")

            try:
                with state.open_regular(write_dir, destination) as handle:
                    info = os.fstat(handle.fileno())
                    if info.st_nlink != 1:
                        refuse("Managed edit refuses a multiply linked target")
                    mode = stat.S_IMODE(info.st_mode)
                    previous = handle.read(LIMIT + 1)
            except FileNotFoundError:
                previous, mode = None, 0o644
            if previous is not None and len(previous) > LIMIT:
                refuse("Managed edit exceeds the size limit")
            expected = (
                hashlib.sha256(previous).hexdigest() if previous is not None else None
            )
            if expected != request["expected_sha256"]:
                refuse("Managed edit file version changed")
            storage.replace_bytes_at(
                parent_fd,
                destination.name,
                desired,
                previous,
                mode=mode & 0o777,
                before_replace=before_replace,
                publication_check=publication_check
                if local_owner is not None
                else None,
            )
    return {
        "path": request["path"],
        "sha256": hashlib.sha256(desired).hexdigest(),
        **(
            {"ownership_id": local_owner}
            if local_owner is not None
            else {"binding_id": binding_id, "assignment_revision": revision}
        ),
    }


def peer_in_child(connection, child_pid):
    # macOS LOCAL_PEERPID at SOL_LOCAL. The kernel supplies the PID.
    peer = struct.unpack("i", connection.getsockopt(0, 2, 4))[0]
    parents = subprocess.run(
        ["/bin/ps", "-axo", "pid=,ppid="],
        check=True,
        capture_output=True,
        text=True,
        timeout=5,
    ).stdout
    ancestry = dict(tuple(map(int, line.split())) for line in parents.splitlines())
    visited = set()
    while peer > 1 and peer not in visited:
        if peer == child_pid:
            return True
        visited.add(peer)
        peer = ancestry.get(peer, 0)
    return False


def serve(listener, child, handler, failed=None, *, peer_root=None):
    listener.settimeout(0.2)
    while child.poll() is None:
        if failed is not None and failed.is_set():
            return EXIT_REFUSED
        try:
            connection, _ = listener.accept()
        except TimeoutError:
            continue
        with connection:
            connection.settimeout(2)
            try:
                if not peer_in_child(connection, peer_root or child.pid):
                    refuse(
                        "Managed edit requester is outside the protected process tree"
                    )
                with connection.makefile("rb") as stream:
                    raw = stream.readline(4 * LIMIT)
                if not raw.endswith(b"\n"):
                    refuse("Invalid or oversized managed edit request")
                reply = {"ok": True, "value": handler(json.loads(raw))}
            except LbError as exc:
                reply = {"ok": False, "error": exc.message}
            except (ValueError, OSError, subprocess.SubprocessError):
                reply = {
                    "ok": False,
                    "error": "Managed edit request or host verification failed",
                }
            try:
                connection.sendall(json.dumps(reply).encode() + b"\n")
            except OSError:
                pass
    return child.returncode


def coordinate(root, log, request, *, verify_host=None):
    from logbook_cli.services import logbook, task_coordination

    action = request["action"]
    if action == "context" and set(request) == {"action"}:
        return logbook.inspect(root, log, no_link_content=True).value
    if action == "identity" and set(request) == {"action"}:
        return managed_identity()
    if action in ("claim", "transfer"):
        return change_ownership(root, log, request, verify_host=verify_host)
    # A send can target an unprotected shell. A binding can introduce an
    # executable that a later trusted send invokes outside this sandbox.
    if action not in ("assign", "unassign"):
        refuse("Unsupported managed coordination action")
    required = {"action", "task_id", "execution_version", "input"}
    if set(request) != required or any(
        not isinstance(request[key], str) or not request[key].strip()
        for key in required - {"input"}
    ):
        refuse("Invalid managed coordination request")
    if "input" in required and not isinstance(request["input"], dict):
        refuse("Managed coordination input must be an object")
    doc = load(root, log)
    _, run = unified.locate(doc.root, doc.path, required=True)
    if not run_ownership.view(run["execution"])["current"]:
        refuse("Managed coordination writes require an admitted coordinator")
    run_ownership.require_coordinator(run)
    # Existing coordination services recheck identity and execution CAS under
    # the writer lock. The Agent never picks the log or a host input file.
    with tempfile.TemporaryDirectory(dir=doc.root, prefix=".lb-host-") as temporary:
        path = Path(temporary) / "request"
        token = request["execution_version"]
        task = request["task_id"]
        path.write_text(json.dumps(request["input"]), encoding="utf-8")
        return task_coordination.mutate(
            root, log, task, str(path), token, False, action
        )


def managed_identity():
    identity = run_ownership.caller()
    _, agent = captain_handoff.live_agent(identity["server"], identity["pane_id"])
    if agent["session_id"] != identity["session_id"]:
        refuse("Native session changed during managed identity read")
    return {"coordinator_identity": identity, "agent_id": agent["agent_id"]}


def change_ownership(root, log, request, *, verify_host=None):
    required = {"action", "execution_version", "basis"}
    if set(request) not in (required, required | {"signature"}):
        refuse("Managed ownership requires execution_version and basis")
    if any(
        not isinstance(request[key], str) or not request[key].strip()
        for key in required
    ):
        refuse("Invalid managed ownership request")
    token, basis = request["execution_version"], request["basis"]
    transfer = request["action"] == "transfer"
    host_check = {"verify_host": verify_host} if verify_host is not None else {}
    if "signature" not in request:
        return run_ownership.change(
            root, log, token, basis, None, True, transfer=transfer, **host_check
        )
    signature = request["signature"]
    if (
        not isinstance(signature, str)
        or len(signature) > 32768
        or not signature.startswith("-----BEGIN SSH SIGNATURE-----\n")
    ):
        refuse("Managed ownership requires a detached SSH signature")
    doc = load(root, log)
    with tempfile.TemporaryDirectory(dir=doc.root, prefix=".lb-host-") as temporary:
        path = Path(temporary) / "signature"
        path.write_text(signature, encoding="utf-8")
        return run_ownership.change(
            root, log, token, basis, str(path), False, transfer=transfer, **host_check
        )


def launch(
    root,
    log,
    cwd,
    output,
    write_dir,
    task_id,
    term,
    binding_id,
    revision,
    command,
    codex_auth_file=None,
    trusted_loopback_proxy=None,
    codex_native_client=None,
):
    if sys.platform != "darwin" or not os.access(SEATBELT, os.X_OK):
        refuse("Protected launch requires macOS Seatbelt")
    machine = run_ownership.machine_id()
    server = os.environ.get("HERDR_SESSION") or "default"
    pane = os.environ.get("HERDR_PANE_ID")
    if not pane or os.environ.get("HERDR_ENV") != "1":
        refuse("Protected launch requires a native Herdr pane")
    if (
        not all(os.isatty(fd) for fd in (0, 1, 2))
        or len({os.ttyname(fd) for fd in (0, 1, 2)}) != 1
    ):
        refuse(
            "Protected launch requires one native terminal for standard input and output"
        )
    scope_identity = captain_handoff.server_identity(server)
    captain_handoff.require_caller_process(server, pane)
    doc = load(root, log)
    cwd, output = directory(cwd), directory(output)
    if (
        not output.is_relative_to(Path("/private/tmp"))
        or inside(output, cwd)
        or inside(output, doc.root)
        or output.stat().st_uid != os.getuid()
        or output.stat().st_mode & 0o077
        or any(output.iterdir())
    ):
        refuse(
            "Output must be an empty private directory under /private/tmp, outside both workspaces"
        )
    if not command or not Path(command[0]).is_absolute():
        refuse("Protected launch requires an explicit absolute launcher")
    scope = (write_dir, task_id, term)
    if any(value is not None for value in scope) and not all(
        value is not None for value in scope
    ):
        refuse("Managed edit lane requires write directory, Task and term")
    if (binding_id is None) != (revision is None) or (
        binding_id is not None and write_dir is None
    ):
        refuse("Explicit managed binding needs both binding ID and assignment revision")
    target_root = directory(write_dir) if write_dir is not None else None
    if target_root is not None and (
        not target_root.is_relative_to(cwd) or inside(cwd, doc.root)
    ):
        refuse("Managed edit directory must be inside a separate business worktree")
    if target_root is not None:
        _, run = unified.locate(doc.root, doc.path, required=True)
        current = run_ownership.view(run["execution"])["current"]
        if (
            not current
            or current["term"] != term
            or current["coordinator"]["machine_id"] != machine
        ):
            refuse("Managed edit launch requires the current local Run term")
        runtime = run["execution"]["tasks"].get(task_id, {})
        if binding_id is not None and (
            runtime.get("current_binding_id") != binding_id
            or runtime.get("assignment_revision") != revision
        ):
            refuse(
                "Managed edit launch requires the current Task binding and assignment"
            )

    def handler(request, verify_host=None):
        nonlocal binding_id, revision
        with request_admission(request):
            if isinstance(request, dict) and "action" in request:
                return coordinate(root, log, request, verify_host=verify_host)
            if target_root is None:
                refuse("This protected launch has no business edit lane")
            result = edit(
                root,
                log,
                cwd,
                target_root,
                task_id,
                term,
                binding_id,
                revision,
                request,
                verify_host=verify_host,
            )
            binding_id, revision = result["binding_id"], result["assignment_revision"]
            return result

    reporter = None
    if codex_native_client is not None:
        from logbook_cli.adapters import herdr
        from logbook_cli.services.native_codex import PaneReporter

        client_path = Path(codex_native_client)
        if (
            not codex_auth_file
            or not client_path.is_absolute()
            or not os.access(client_path, os.X_OK)
        ):
            refuse(
                "Protected native Codex requires scratch auth and an absolute client executable"
            )
        live = (
            herdr.invoke("local", "pane", "get", pane, server=server)
            .get("result", {})
            .get("pane", {})
        )
        terminal = live.get("terminal_id")
        if (
            live.get("pane_id") != pane
            or not terminal
            or live.get("agent_session") is not None
        ):
            refuse("Protected native Codex requires a fresh Herdr pane")
        reporter = PaneReporter(server, pane, scope_identity["socket"], terminal)

    return run_protected(
        cwd,
        output,
        command,
        handler,
        codex_auth_file=codex_auth_file,
        trusted_loopback_proxy=trusted_loopback_proxy,
        codex_native_client=codex_native_client,
        reporter=reporter,
    )


def request_admission(request):
    # The protected client cannot consult the host user registry. The broker
    # admits each authenticated write without holding a gate for a whole seat.
    if isinstance(request, dict):
        action = request.get("action")
        if action in ("context", "identity") or (
            action in ("claim", "transfer") and "signature" not in request
        ):
            return nullcontext()
    return captain_handoff.admission()


def run_protected(
    cwd,
    output,
    command,
    handler,
    *,
    codex_auth_file=None,
    trusted_loopback_proxy=None,
    codex_native_client=None,
    reporter=None,
):
    with tempfile.TemporaryDirectory(dir="/private/tmp", prefix="lbhost-") as temporary:
        scratch = Path(temporary)
        address = scratch / "s"
        policy = profile(output, address, trusted_loopback_proxy)
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(address))
            listener.listen()
            verify_profile(policy, scratch, output)
            scratch_output = output / "tmp"
            scratch_output.mkdir(mode=0o700)
            env = dict(
                os.environ, **{SOCKET_ENV: str(address), "TMPDIR": str(scratch_output)}
            )
            if codex_auth_file:
                auth = Path(codex_auth_file)
                info = auth.lstat()
                if (
                    not auth.is_absolute()
                    or not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_mode & 0o077
                ):
                    refuse("Codex auth must name a private operator-owned regular file")
                codex_state = output / "codex"
                codex_state.mkdir(mode=0o700)
                (codex_state / "auth.json").symlink_to(auth)
                env["CODEX_HOME"] = str(codex_state)
                configure_codex_trust(env)
            if codex_native_client:
                return launch_native_codex(
                    cwd,
                    output,
                    command,
                    handler,
                    listener,
                    scratch,
                    env,
                    policy,
                    codex_native_client,
                    reporter,
                )
            with subprocess.Popen(
                [SEATBELT, "-p", policy, *command], cwd=cwd, env=env, close_fds=True
            ) as child:
                try:
                    return serve(listener, child, handler)
                finally:
                    if child.poll() is None:
                        child.kill()


def launch_native_codex(
    cwd, output, command, handler, broker, scratch, env, policy, client, reporter
):
    from logbook_cli.services import native_codex

    endpoint = scratch / "c"
    client_policy = profile(output, None, native_endpoint=endpoint)
    verify_profile(client_policy, scratch, output)
    client_home = output / "codex-tui"
    client_home.mkdir(mode=0o700)
    identity = native_codex.Session(cwd, reporter.report)
    relay = None
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(endpoint))
        listener.listen(1)
        with subprocess.Popen(
            [SEATBELT, "-p", policy, *command, "app-server", "--listen", "stdio://"],
            cwd=cwd,
            env=env,
            close_fds=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            start_new_session=True,
        ) as backend:
            try:
                with subprocess.Popen(
                    [
                        SEATBELT,
                        "-p",
                        client_policy,
                        client,
                        "--remote",
                        f"unix://{endpoint}",
                    ],
                    cwd=cwd,
                    env=env | {"CODEX_HOME": str(client_home)},
                    close_fds=True,
                ) as frontend:
                    relay = Thread(
                        target=native_codex.relay,
                        args=(listener, frontend, backend, identity, peer_in_child),
                        daemon=True,
                    )
                    relay.start()

                    def require_live():
                        if (
                            identity.failed.is_set()
                            or frontend.poll() is not None
                            or backend.poll() is not None
                            or not identity.session_id
                        ):
                            refuse("Protected Codex native thread is not verified")
                        if reporter.session() != identity.session_id:
                            refuse("Protected Codex native session changed")

                    def guarded(request):
                        require_live()
                        return handler(request, require_live)

                    try:
                        return serve(
                            broker,
                            frontend,
                            guarded,
                            identity.failed,
                            peer_root=backend.pid,
                        )
                    finally:
                        identity.failed.set()
                        if frontend.poll() is None:
                            frontend.kill()
            finally:
                # The registered wrapper may have retained descendants.
                try:
                    os.killpg(backend.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                if relay is not None:
                    relay.join(timeout=65)
                if identity.registration_attempt:
                    reporter.clear(identity.registration_attempt)


def configure_codex_trust(env):
    """Use Apple's PEM roots without opening the macOS keychain service."""
    if env.get("CODEX_CA_CERTIFICATE") or env.get("SSL_CERT_FILE"):
        return
    try:
        info = MACOS_CA_BUNDLE.lstat()
    except OSError as exc:
        raise LbError("macOS system CA bundle is unavailable", EXIT_REFUSED) from exc
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        refuse(
            "macOS system CA bundle must be root-owned and read-only to the operator"
        )
    env["SSL_CERT_FILE"] = str(MACOS_CA_BUNDLE)


def request_host(request):
    address = os.environ.get(SOCKET_ENV)
    if not address:
        refuse("Managed requests are available only through the protected host")
    data = json.dumps(request, ensure_ascii=False).encode() + b"\n"
    if len(data) >= 4 * LIMIT:
        refuse("Managed edit request exceeds the size limit")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(30)
        client.connect(address)
        client.sendall(data)
        with client.makefile("rb") as stream:
            reply = json.loads(stream.readline(LIMIT))
    if not reply["ok"]:
        refuse(reply["error"])
    return reply["value"]
