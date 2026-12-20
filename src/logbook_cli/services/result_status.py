"""Resume a result from observable facts and an optional scoped failure."""

from logbook_cli import repository, state, task_identity, views
from logbook_cli.commands.common import query_gap, query_scope
from logbook_cli.document import EXIT_PATH, EXIT_USAGE, LbError
from logbook_cli.models import Field
from logbook_cli.services import step_receipts, task_coordination
from logbook_cli.services.common import query_snapshot, query_step


def steps_for(unified, saved, synced, registered, complete, blockers):
    steps = []

    def add(operation, context, done, source, holds=()):
        steps.append(
            query_step(
                operation,
                required_context=context,
                source=source,
                satisfied=done,
                blocked_by=holds if not done else (),
            )
        )

    if unified:
        add("task artifact", "document", saved, "markdown")
        add(
            "log sync-state",
            "document",
            saved and (synced or complete and registered),
            "projection",
            [] if saved else ["task artifact"],
        )
        add(
            "task result-source",
            "execution",
            registered,
            "execution",
            blockers or ([] if saved and synced else ["log sync-state"]),
        )
        add(
            "task complete",
            "document",
            complete,
            "markdown",
            blockers or ([] if registered and synced and saved else ["verify_result"]),
        )
        add(
            "log sync-state",
            "document",
            complete and synced,
            "completion_projection",
            [] if complete else ["task complete"],
        )
    else:
        add("task record-result", "document", registered, "submission", blockers)
        add(
            "task accept",
            "document",
            complete,
            "acceptance",
            blockers or ([] if registered else ["task record-result"]),
        )
    return steps


def result_status(root, log, *, task_id, ref, receipt_file=None):
    if not ref.strip() or not ref.isprintable():
        raise LbError("invalid reference", EXIT_USAGE)
    snap = query_snapshot(root, log, with_execution=True)
    doc = snap.doc
    try:
        task, _, item = task_identity.lookup(doc, task_id)
    except LbError as exc:
        raise LbError(
            "missing_identity"
            if "unknown task ID" in exc.message
            else "invalid_identity",
            EXIT_PATH,
        ) from exc
    scope = query_scope(doc, task_id=task_id)
    target = {k: scope[k] for k in ("log_path", "task_id", "run_id")} | {"ref": ref}
    prior = step_receipts.read_failure(doc, receipt_file, target)
    expected = prior["scope"] if prior else {}
    digest = task_identity.criteria(task)
    blockers = []
    provenance = None
    saved = ref in repository.artifact_refs(task)
    synced = doc.sync_status == "synced"
    if snap.run:
        shown = task_coordination.show_snapshot(doc, snap.run, task_id)
        runtime = shown["runtime"]
        provenance = runtime["result_sources"].get(ref)
        registered = provenance is not None
        old = (
            snap.run["documents"]
            .get(state.section(doc.path, doc.root), {})
            .get("tasks", {})
            .get(task_id, {})
        )
        if old and (
            old.get("text") != task.text
            or old.get("conditions")
            != [a.value for a in task.annotations if a.kind is Field.ACCEPTANCE]
        ):
            blockers.append("criteria_changed")
        if registered:
            source = provenance["source"]
            binding = source.get("binding_id")
            if binding and binding not in runtime["execution_bindings"]:
                blockers.append("verify_original_binding")
            if (
                "version_ref" in expected
                and expected["version_ref"] != provenance.get("version_ref")
            ) or ("binding_id" in expected and expected["binding_id"] != binding):
                blockers.append("use_distinct_versioned_ref")
            if not saved:
                blockers.append("reference_changed")
        elif (
            "binding_id" in expected
            and expected["binding_id"] not in runtime["execution_bindings"]
        ):
            blockers.append("verify_original_binding")
    else:
        submission = item.get("submission", {})
        registered = ref in submission.get("evidence", []) or ref == submission.get(
            "candidate"
        )
        saved = saved or registered
        if submission and not registered:
            blockers.append("reference_changed")
        if submission and submission.get("criteria_digest") != digest:
            blockers.append("criteria_changed")
    if (
        expected.get("criteria_digest", digest) != digest
        and "criteria_changed" not in blockers
    ):
        blockers.append("criteria_changed")
    complete = task.effective_state == "done"
    if prior and prior["failure"] == "unknown_delivery":
        blockers.append("reconcile_original_operation")
    if task.human or task.effective_state not in {"pending", "active", "done"}:
        blockers.append("verify_decision")
    steps = steps_for(
        doc.markdown_authority, saved, synced, registered, complete, blockers
    )
    pending = [s["operation"] for s in steps if s["state"] != "satisfied"]
    decision = "review" if blockers else pending[0] if pending else "recorded"
    if complete and saved and not synced and snap.run and not blockers:
        decision = "log sync-state"
    gaps = [
        query_gap(
            k,
            task_id,
            owner="Captain",
            next_action="review_original_evidence",
            retry_safe=False,
        )
        for k in blockers
    ]
    source = (provenance or {}).get("source", {})
    return dict(
        scope=scope,
        ref=ref,
        decision=decision,
        sources=views.query_sources(doc),
        gaps=gaps,
        document_saved=saved,
        projection=doc.sync_status if snap.run else "legacy",
        source_registered=registered,
        original_binding=source.get("binding_id"),
        subject_id=source.get("subject_id"),
        version_ref=(provenance or {}).get("version_ref"),
        criteria_digest=digest,
        completion=task.effective_state,
        prior_failure=prior or "unknown",
        applicability="recheck"
        if blockers
        else "verify_before_completion"
        if not complete
        else "recorded",
        expected_binding=expected.get("binding_id"),
        steps=steps,
        remaining=pending,
        text=f"{task_id}: {decision} / {task.effective_state} / prior failure: {prior['failure'] if prior else 'unknown'}",
    )
