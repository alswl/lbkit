"""Read-only checkpoints for create-once workflow instances."""

from logbook_cli import execution, repository, state, unified, views
from logbook_cli.commands.common import query_gap
from logbook_cli.document import EXIT_REFUSED, LbError, root_path, safe_path
from logbook_cli.services import startup_prompt as startup
from logbook_cli.services import workflow_pairs as pairs
from logbook_cli.services import workflow_publication as publication
from logbook_cli.services import workflows


def binding_status(run, main, paths):
    if not run:
        return "pending"
    identity = run["identity"]
    if (
        identity["log_path"] != main
        or len(set(paths)) != 3
        or set(identity["document_paths"]) != set(paths)
    ):
        return "conflict"
    return "complete"


def next_steps(main, receipt, bindings, prompt, thinking, missing, synced):
    if not main:
        return (
            ["preview_main", "create_main"]
            if receipt == "absent" and bindings == "pending"
            else ["verify_original_publication"]
        )
    if receipt != "verified":
        return ["verify_original_receipt"]
    if bindings == "conflict":
        return ["resolve_binding"]
    if bindings == "unknown":
        return ["verify_host_owner"]
    steps = []
    if prompt != "matched":
        steps.append(
            "prepare_prompt"
            if prompt == "missing" and bindings in {"pending", "unindexed"}
            else "review_prompt"
        )
    if thinking != "verified":
        steps.append(
            "prepare_thinking"
            if thinking == "missing" and bindings in {"pending", "unindexed"}
            else "verify_thinking"
        )
    if steps:
        return steps
    if bindings == "unindexed":
        return ["verify_host_index"]
    if bindings == "pending":
        return ["initialize_run"]
    if missing:
        return ["identify_tasks"]
    return [] if synced else ["sync_state"]


def original(base, main, name, saved, rendered, run):
    if not saved or not saved.exists():
        return "missing", None
    try:
        store = publication.private_store(base, saved.parent)
        docs_only = saved != publication.receipt_path(base, main, store)
        _, _, selection = startup.prove_receipt(
            base,
            main,
            name,
            saved,
            store,
            rendered,
            docs_only,
            managed_replay=bool(run and not docs_only),
        )
        return "verified", selection
    except LbError:
        return "conflict", None


def instance_status(root, log, *, name, input_file, receipt_file=None):
    base = root_path(root)
    main = base / log
    if (
        not startup.physical(base, main)
        or main.is_relative_to(base / "workflows")
        or not main.parent.is_dir()
    ):
        pairs.refuse("invalid main path")
    rendered = pairs.instance_preview(root, name, input_file)
    saved = None
    if receipt_file:
        saved = base / receipt_file
        if not startup.physical(base, saved):
            pairs.refuse("invalid receipt path")
        if saved.exists():
            safe_path(base, str(saved))
    paths = dict(main=main.relative_to(base).as_posix(), prompt=None, thinking=None)
    present, data = startup.fingerprint(base, main, absent=True)
    _, run = unified.locate(base, main)
    project = state.project(main, base)
    if main.parent == project / "docs" and not (project / "mind.yaml").exists():
        for role in ("prompt", "thinking"):
            folder = "prompts" if role == "prompt" else "thinking"
            paths[role] = (project / folder / main.name).relative_to(base).as_posix()
    key = state.section(main, base)
    observations = {}
    if saved:
        observations[saved] = startup.fingerprint(base, saved, absent=True)
    receipt = "unknown" if saved else "absent"
    selection = None
    if present:
        receipt, selection = original(base, main, name, saved, rendered, run)
    prompt = thinking = "unknown"
    bindings = "pending" if not run else "conflict"
    sync = {}
    missing = []
    rows = []
    if present:
        doc = repository.markdown_document(
            data, main, base, resolution_records=repository.resolution_sources(run, key)
        )
        rows = views.query_tasks(doc)
        missing = [r["locator"] for r in rows if r["identity_gap"]]
        sync["main"] = repository.sync_status(doc, run)
        try:
            owner = startup.instance_owner(base, main)
        except LbError:
            owner = None
        if owner:
            (p, t), indexed, article = owner
        elif not (project / "mind.yaml").exists() and main.parent == project / "docs":
            p, t = (project / k / main.name for k in ("prompts", "thinking"))
            indexed, article = False, None
        else:
            p = t = None
        if p and t:
            targets = [main, p, t]
            paths.update(
                prompt=p.relative_to(base).as_posix(),
                thinking=t.relative_to(base).as_posix(),
            )
            bindings = binding_status(
                run, key, [state.section(item, base) for item in targets]
            )
            if any(
                unified.locate(base, item)[1] != run
                or execution.find_legacy(base, item, include_thinking=True)[0]
                for item in targets
            ):
                bindings = "conflict"
            if bindings != "conflict" and not indexed and (owner or not run):
                bindings = "unindexed" if owner else "unknown"
            expected = rendered["startup_prompt"]
            if article:
                expected = startup.article_prompt(expected, article)
            for role, target in (("prompt", p), ("thinking", t)):
                found, raw = startup.fingerprint(base, target, absent=True)
                observations[target] = (found, raw)
                if not found:
                    if role == "prompt":
                        prompt = "missing"
                    else:
                        thinking = "missing"
                    continue
                parsed = repository.markdown_document(raw, target, base)
                sync[role] = repository.sync_status(parsed, run)
                if role == "prompt":
                    prompt = "matched" if raw == expected.encode() else "edited"
                else:
                    try:
                        provenance = workflows.read_creation_provenance(parsed)
                        pinned = pairs.read_selection(parsed)
                        thinking = (
                            "verified"
                            if selection
                            and provenance == rendered["provenance"]
                            and pinned == selection
                            else "review"
                        )
                    except LbError:
                        thinking = "conflict"
        else:
            bindings = (
                "conflict"
                if run
                and (
                    run["identity"]["log_path"] != key
                    or len(run["identity"]["document_paths"]) != 3
                )
                else "unknown"
            )
    steps = next_steps(
        bool(present),
        receipt,
        bindings,
        prompt,
        thinking,
        missing,
        len(sync) == 3 and all(x == "synced" for x in sync.values()),
    )
    if (
        startup.fingerprint(base, main, absent=True) != (present, data)
        or unified.locate(base, main)[1] != run
        or any(
            startup.fingerprint(base, item, absent=True) != value
            for item, value in observations.items()
        )
        or pairs.instance_preview(root, name, input_file) != rendered
    ):
        raise LbError("instance changed", EXIT_REFUSED)
    if any(
        row["identity_gap"] in {"invalid_identity", "duplicate_identity"}
        for row in rows
    ) and steps == ["identify_tasks"]:
        steps = ["resolve_task_identity"]
    decision = steps[0] if steps else "complete"
    return dict(
        scope=dict(
            log_path=paths["main"],
            run_id=run["identity"]["run_id"] if run else None,
            route_ref=None,
            task_id=None,
        ),
        sources=[v for v in paths.values() if v],
        decision=decision,
        gaps=[
            query_gap(
                step, paths["main"], owner="Captain", next_action=step, retry_safe=False
            )
            for step in steps
        ],
        workflow=name,
        template_ref=rendered["selection"],
        slots=rendered["provenance"]["inputs"],
        paths=paths,
        receipt=receipt,
        main="present" if present else "missing",
        prompt=prompt,
        thinking=thinking,
        bindings=bindings,
        task_ids=[r["id"] for r in rows],
        missing_ids=missing,
        sync=sync,
        steps=steps,
        text=f"{name} {paths['main']} receipt={receipt} bindings={bindings} "
        + (" -> ".join(steps) or "complete"),
    )
