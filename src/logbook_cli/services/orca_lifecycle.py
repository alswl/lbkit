"""Run-authorized Orca launch and release of lb control."""

import os
import shutil

from logbook_cli import configuration, records, unified
from logbook_cli.adapters import orca
from logbook_cli.document import EXIT_REFUSED, LbError, require_preflight_clear
from logbook_cli.lifecycle import get
from logbook_cli.repository import read_document, require_synced
from logbook_cli.services import orca_claim, orca_ownership, run_ownership
from logbook_cli.services.common import Result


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
        with unified.writer(doc.root, doc.path, dry_run):
            doc = read_document(root, log)
            path, run = unified.locate(doc.root, doc.path, required=True)
            check_token(run, execution_token)
            require_preflight_clear(doc)
            if doc.sync_status != "synced" or get(doc)["value"] != "active":
                raise LbError("Orca launch requires a synced, active Logbook", EXIT_REFUSED)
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
            request = {
                "agent": resolved["agent_id"], "mapping": mapping,
                "config_digest": resolved["agent_digest"], "executable": executable,
                "runtime_id": runtime, "instance_id": instance, "selector": selector,
                "worktree_id": worktree_id, "working_directory": working_directory,
            }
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
            worktree_id=worktree_id,
        )
        with unified.writer(doc.root, doc.path):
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
    with unified.writer(doc.root, doc.path, dry_run):
        doc, _ = require_synced(root, log, task_id)
        path, run = unified.locate(doc.root, doc.path, required=True)
        check_token(run, execution_token)
        execution = run["execution"]
        binding = orca_ownership.active_binding(execution, task_id)
        if not binding or binding["id"] != binding_id or binding["adapter"] != "orca":
            raise LbError("Orca release requires the current Task binding", EXIT_REFUSED)
        if any(
            operation["request"].get("task_id") == task_id
            and operation["request"].get("binding_id") == binding_id
            and orca_claim.status(operation) not in {"not_submitted", "result"}
            for operation in execution["operations"].values()
        ):
            raise LbError("Orca release requires settled business operations", EXIT_REFUSED)
        with orca_ownership.reserve(doc, run, task_id, binding, dry_run=dry_run, require_existing=True):
            orca.inspect(binding, orca.configured_executable(doc.root))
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
