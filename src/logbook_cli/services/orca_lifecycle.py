"""Run-authorized Orca launch and release of lb control."""

import os
import shlex
import shutil
import sys
from pathlib import Path

from logbook_cli import configuration, records, unified
from logbook_cli.adapters import orca
from logbook_cli.document import EXIT_REFUSED, LbError, require_preflight_clear
from logbook_cli.lifecycle import get
from logbook_cli.repository import read_document, require_synced
from logbook_cli.services import orca_ownership, readiness, run_ownership
from logbook_cli.services.common import Result


def launcher_path():
    current = Path(sys.argv[0]).resolve()
    fallback = Path(__file__).resolve().parents[3] / "bin" / "lb"
    for path in (current, fallback):
        if path.name == "lb" and path.is_file() and os.access(path, os.X_OK):
            return str(path)
    raise LbError("Cannot identify the absolute lb executable for Orca bootstrap", EXIT_REFUSED)


def receiver_prompt(doc, directory, executable, launcher):
    command = shlex.join([
        "env", f"ORCA_CLI_COMMAND={executable}", launcher, "--root", str(doc.root),
        "agent", "orca",
    ])
    log = shlex.quote(doc.path.relative_to(doc.root).as_posix())
    mail = shlex.join([executable, "orchestration", "check", "--environment", "local",
                       "--types", "dispatch", "--json"])
    return f"""You are the lb Task receiver for one assigned Logbook.
Work from {shlex.quote(directory)}. Control root: {shlex.quote(str(doc.root))}.
Use this exact lb command prefix: {command}
The assigned Logbook argument is {log}. Use only this Logbook.
For this launch turn, output exactly lb-orca-ready as visible assistant text and end the turn.
Do not check, poll, or wait for mail on the launch turn. Orca wakes this seat for mail.

On a mail wake, read only your own inbox with one bounded tool invocation:
{mail}
Do not add --wait or set a different terminal, sender, or Run. Use the original message ID and
the value following lb-orca-notice in the dispatch body. With the command prefix above:
1. Run claim-context {log} --notice NOTICE --message-id MESSAGE_ID --json.
   If it reports started and you lost the original claim response, use the recovery in step 4
   with the original challenge. Do not prepare another claim.
2. Use its version_token in claim-prepare {log} --notice NOTICE --message-id MESSAGE_ID
   --expect-execution-version TOKEN --json. lb selects and verifies a persistent ancestor.
   If selection is missing or ambiguous, use ps -o pid=,ppid=,comm= -p "$$" and follow PPIDs
   until you identify the persistent native agent process. Retry with --anchor-pid PID only
   for that ancestor. Never use your short-lived tool shell or an unrelated process.
3. Output only the returned assistant_reply as a visible assistant message and end the turn.
   Keep the challenge and original notice/message ID in this conversation for the next wake.
4. On the continuation wake, do not replace the original message ID with the wake message ID.
   Run claim-context for the token; it waits briefly for the original receipt. If awaiting_claim,
   run claim {log} --notice NOTICE --message-id MESSAGE_ID --challenge CHALLENGE
   --expect-execution-version TOKEN --json. If claim fails or its response is missing, read
   claim-context again. If it reports started and you did not receive the instruction, invoke
   claim-recover {log} --notice NOTICE --message-id MESSAGE_ID --challenge CHALLENGE
   --expect-execution-version CURRENT_TOKEN --json from the same process context.
5. After claim or claim-recover returns the instruction, resume that operation without repeating work. Write the result to a file
   inside the control root. Run result-prepare {log} --notice NOTICE --message-id MESSAGE_ID
   --result-file FILE --expect-execution-version TOKEN --json with the current token.
6. Output only the returned assistant_reply and end the turn. On the next continuation wake,
   run result {log} --notice NOTICE --message-id MESSAGE_ID --result-file FILE
   --challenge RESULT_CHALLENGE --expect-execution-version TOKEN --json.
Run the next command in the same wake that supplies its prerequisites. Reading mail is not
pickup. Never treat an unrelated message as permission to work. If there is no matching
dispatch or a guarded command refuses, report that status and end the turn. Do not block in check.
"""


def check_token(run, token):
    if unified.section_token(run, "execution") != token:
        raise LbError("execution version conflict; reread Run", EXIT_REFUSED)
    run_ownership.require_coordinator(run)


def launch(root, log, agent, worktree_id, working_directory, operation_id,
           execution_token, dry_run, retry_launch):
    records.single_line(operation_id, "operation_id")
    resolved = configuration.resolve(root, agent, runtime_adapter="orca")
    config = resolved["agent"]
    if not config or config["status"] != "available" or "orca" not in config:
        raise LbError("available agent requires an explicit Orca launch mapping", EXIT_REFUSED)
    mapping = configuration.orca_mapping(config["orca"])
    executable = shutil.which(orca.configured_executable(root))
    if executable is None or not os.path.isabs(executable):
        raise LbError("official Orca executable unavailable", EXIT_REFUSED)
    doc = read_document(root, log)
    with run_ownership.transport_fence(doc, dry_run=dry_run):
        runtime, worktrees = orca.inventory(executable, "worktree", "worktrees")
        worktree = orca.unique(worktrees, lambda row: row.get("id") == worktree_id, "worktree")
        instance = worktree.get("instanceId")
        if not instance or worktree.get("path") != working_directory:
            raise LbError("Orca launch worktree does not match its configured location", EXIT_REFUSED)
        selector = orca.worktree_selector(executable, {
            "runtime_locator": {
                "runtime_id": runtime, "worktree_id": worktree_id,
                "worktree_instance_id": instance,
            },
            "work_context": {"working_directory": working_directory},
        })
        installed_runtime, installed = orca.request(
            executable, "agent", "installed", "--worktree", selector,
        )
        if installed_runtime != runtime:
            raise LbError("Orca runtime changed before launch", EXIT_REFUSED)
        orca.unique(
            orca.rows(installed, "agents"),
            lambda item: item.get("id") == mapping["agent_id"],
            "registered agent ID",
        )
        launcher = launcher_path()
        prompt = receiver_prompt(doc, working_directory, executable, launcher)
        request = {
            "cli_launcher": launcher, "bootstrap_digest": unified.digest(prompt),
            "agent": resolved["agent_id"], "mapping": mapping,
            "config_digest": resolved["agent_digest"], "executable": executable,
            "runtime_id": runtime, "instance_id": instance, "selector": selector,
            "worktree_id": worktree_id, "working_directory": working_directory,
        }
        with unified.retry_writer(doc.root, doc.path, dry_run):
            doc = read_document(root, log)
            path, run = unified.locate(doc.root, doc.path, required=True)
            check_token(run, execution_token)
            require_preflight_clear(doc)
            if doc.sync_status != "synced" or get(doc)["value"] != "active":
                raise LbError("Orca launch requires a synced, active Logbook", EXIT_REFUSED)
            launches = run["execution"].setdefault("orca_launches", {})
            previous = launches.get(operation_id)
            native_retry = None
            if previous:
                if previous["request"] != request:
                    raise LbError("Orca launch ID already binds another request", EXIT_REFUSED)
                if previous["status"] != "unknown":
                    return Result({"launch": previous, "replayed_record": True,
                                   "version_token": execution_token})
                native_retry = previous.get("native_operation_id")
                if not retry_launch or not native_retry:
                    raise LbError("Orca launch outcome unknown; reconcile without fresh launch", EXIT_REFUSED)
            elif retry_launch:
                raise LbError("Orca retry requires an existing launch operation", EXIT_REFUSED)
            elif any(
                item["status"] == "unknown"
                and item["request"]["worktree_id"] == worktree_id
                for item in launches.values()
            ):
                raise LbError("unresolved Orca launch in this worktree", EXIT_REFUSED)
            if dry_run:
                return Result({"dry_run": True, "request": request,
                               "native_retry": native_retry, "version_token": execution_token})
            intent = previous or {"request": request, "status": "unknown"}
            launches[operation_id] = intent
            if previous is None:
                unified.publish_run(doc.root, path, run)

        evidence = orca.launch(
            executable, mapping, selector, working_directory, runtime, native_retry,
            worktree_id=worktree_id, prompt=prompt,
        )
        with unified.retry_writer(doc.root, doc.path):
            path, run = unified.locate(doc.root, doc.path, required=True)
            launches = run["execution"]["orca_launches"]
            if launches.get(operation_id) != intent:
                raise LbError("Orca launch intent changed; reconcile without fresh launch", EXIT_REFUSED)
            launches[operation_id] = saved = intent | evidence
            unified.publish_run(doc.root, path, run)
            return Result({"launch": saved, "version_token": unified.section_token(run, "execution")},
                          0 if saved["status"] == "launched" else EXIT_REFUSED)


def release(root, log, task_id, binding_id, execution_token, dry_run):
    doc, _ = require_synced(root, log, task_id)
    _, snapshot = unified.locate(doc.root, doc.path, required=True)
    check_token(snapshot, execution_token)
    observed = orca_ownership.active_binding(snapshot["execution"], task_id)
    if not observed or observed["id"] != binding_id or observed["adapter"] != "orca":
        raise LbError("Orca release requires the current Task binding", EXIT_REFUSED)
    orca.inspect(observed, orca.configured_executable(doc.root))
    with unified.retry_writer(doc.root, doc.path, dry_run):
        doc, _ = require_synced(root, log, task_id)
        path, run = unified.locate(doc.root, doc.path, required=True)
        check_token(run, execution_token)
        execution = run["execution"]
        binding = orca_ownership.active_binding(execution, task_id)
        if not binding or binding["id"] != binding_id or binding["adapter"] != "orca":
            raise LbError("Orca release requires the current Task binding", EXIT_REFUSED)
        readiness.require_binding_settled(execution, task_id)
        with orca_ownership.reserve(doc, run, task_id, binding, dry_run=dry_run, require_existing=True):
            if not dry_run:
                execution["tasks"][task_id]["current_binding_id"] = None
                unified.publish_run(doc.root, path, run)
        return Result({
            "released": not dry_run, "binding_id": binding_id, "runtime_closed": False,
            "version_token": unified.section_token(run, "execution"),
        })


def launch_status(root, log, operation_id):
    doc = read_document(root, log, load_dependencies=False)
    _, run = unified.locate(doc.root, doc.path, required=True)
    launch_record = run["execution"].get("orca_launches", {}).get(operation_id)
    if launch_record is None:
        raise LbError("Orca launch operation not found", EXIT_REFUSED)
    return Result({
        "launch": launch_record,
        "version_token": unified.section_token(run, "execution"),
    })
