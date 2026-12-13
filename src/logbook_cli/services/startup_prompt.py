"""Create-once startup publication for registered category and bundle minds."""

import hashlib
import json
import os
import subprocess

from logbook_cli import execution, state, unified
from logbook_cli.document import EXIT_REFUSED, LbError, root_path, safe_path
from logbook_cli.services import workflow_pairs as pairs
from logbook_cli.services import workflow_publication as publication
from logbook_cli.services.common import Result
from logbook_cli.storage import legacy_document_lock


def host(root, project, *args):
    try:
        result = subprocess.run(
            ["mf", "--root", str(root), "-p", str(project), "--json", *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        return json.loads(result.stdout)["data"]
    except (OSError, subprocess.SubprocessError, KeyError, ValueError) as exc:
        raise LbError(
            "mf host identity unavailable; inspect the selected project", EXIT_REFUSED
        ) from exc


def initialize(
    root, name, inputs, token, log, receipt_file, project, mind, preview, dry_run
):
    base = root_path(root)
    main = safe_path(base, log)
    with legacy_document_lock(base, state.project(main, base), shared=True):
        return _inspect_and_publish(
            base,
            main,
            name,
            inputs,
            token,
            receipt_file,
            project,
            mind,
            preview,
            dry_run,
        )


def _inspect_and_publish(
    base, main, name, inputs, token, receipt_file, project, mind, preview, dry_run
):
    from ruamel.yaml import YAML, YAMLError

    project_path = base / project
    if project_path.resolve() != project_path or not project_path.is_relative_to(base):
        pairs.refuse("project must be an in-root physical directory")
    saved = safe_path(base, receipt_file)
    store = publication.private_store(base, saved.parent)
    if saved != publication.receipt_path(base, main, store):
        pairs.refuse("requires the original owner-private publication receipt")
    try:
        receipt = state.decode_json(state.read_regular(base, saved))
        if not isinstance(receipt, dict):
            raise ValueError("expected a receipt object")
    except ValueError as exc:
        raise LbError("invalid original publication receipt", EXIT_REFUSED) from exc
    rendered = pairs.render(str(base), name, inputs, token).value
    try:
        config = YAML(typ="safe").load(
            safe_path(base, str(project_path / "mind.yaml")).read_text()
        )
        layout = config.get("content_layout") if isinstance(config, dict) else None
    except YAMLError as exc:
        raise LbError("invalid host layout metadata", EXIT_REFUSED) from exc
    if layout not in {"category", "bundle"}:
        pairs.refuse("startup publication requires a category or bundle project")
    owner = host(base, project_path, "mind", "show", mind)
    outputs = [item for item in owner["outputs"] if project_path / item["path"] == main]
    if (
        layout not in {"category", "bundle"}
        or owner["name"] != mind
        or not mind
        or os.path.basename(mind) != mind
        or mind in {".", ".."}
        or len(outputs) != 1
        or outputs[0]["mind_identity"] != owner["identity"]
    ):
        pairs.refuse("main must be one host-resolved output of the requested mind")
    relative = f"prompts/{mind}.md" if layout == "category" else f"{mind}/prompt.md"
    path = project_path / relative
    # Role paths are layout-derived before publication. Check the complete host
    # catalog for conflicting owners, including case-equivalent mind names.
    members = host(base, project_path, "mind", "list")["minds"]
    owners = [
        member["identity"]
        for member in members
        if member["name"].casefold() == mind.casefold()
    ]
    if owners != [owner["identity"]]:
        pairs.refuse("ambiguous host mind identity")
    for member in members:
        if member["identity"] == owner["identity"]:
            continue
        if relative in member["roles"].values() or any(
            project_path / item["path"] == main for item in member["outputs"]
        ):
            pairs.refuse("host output or startup role has multiple owners")
    role = owner["roles"].get("prompt")
    if (
        role not in {None, relative}
        or path.resolve() != path
        or not path.parent.is_dir()
    ):
        pairs.refuse(
            "conflicting role, unsafe path or missing approved parent directory"
        )
    candidate = rendered["startup_prompt"]
    present = path.exists()
    current = safe_path(base, str(path)).read_bytes() if present else b""
    related = {main, path}
    related.update(project_path / item["path"] for item in owner["outputs"])
    thinking = f"thinking/{mind}.md" if layout == "category" else f"{mind}/thinking.md"
    related.add(project_path / thinking)
    if owner["roles"].get("thinking") not in {None, thinking}:
        pairs.refuse("conflicting host Thinking identity")
    if any(
        item.resolve() != item or not item.is_relative_to(project_path)
        for item in related
    ):
        pairs.refuse("unsafe host membership")
    bound = any(
        unified.locate(base, item)[0]
        or execution.find_legacy(base, item, include_thinking=True)[0]
        for item in related
    )
    if bound:
        return Result(
            {
                "action": "preserve",
                "reason": "existing Run binding; compare its complete identity before continuation",
                "path": str(path.relative_to(base)),
                "diff": pairs.difference_text(relative, current.decode(), candidate),
                "published": False,
            }
        )
    if (
        receipt.get("dry_run") is not False
        or receipt.get("path") != main.relative_to(base).as_posix()
        or receipt.get("provenance") != rendered["provenance"]
        or receipt.get("selection")
        != {**rendered["selection"], "main": main.relative_to(base).as_posix()}
        or receipt.get("publication_identity") != publication.file_identity(main.stat())
        or receipt.get("content_token") != hashlib.sha256(main.read_bytes()).hexdigest()
        or receipt["content_token"] != rendered["content_token"]
    ):
        pairs.refuse(
            "original successful pair create receipt and unchanged new main required"
        )
    completed = publication.receipt_path(base, path, store)
    attempted = completed.with_suffix(".intent").exists()
    stage = completed.with_suffix(".stage")
    attributable = present and stage.exists() and stage.samefile(path)
    if completed.exists() and not present:
        pairs.refuse("previously published Prompt is missing; preserve Run identity")

    result = {
        "path": str(path.relative_to(base)),
        "mind": owner["identity"],
        "diff": pairs.difference_text(relative, current.decode(), candidate),
        "action": "preserve" if present else "create",
        "dry_run": dry_run,
        "bindings": "pending_host_readback",
    }
    manifest = [
        str(base),
        receipt,
        rendered["render_input"],
        owner,
        layout,
        result["path"],
        present,
        hashlib.sha256(current).hexdigest(),
        candidate,
    ]
    result["preview_token"] = pairs.check_preview(manifest, preview, dry_run)

    def verify_source():
        if (
            publication.file_identity(main.stat()) != receipt["publication_identity"]
            or hashlib.sha256(state.read_regular(base, main)).hexdigest()
            != receipt["content_token"]
            or host(base, project_path, "mind", "list")["minds"] != members
            or pairs.render(str(base), name, inputs, token).value != rendered
        ):
            pairs.refuse("startup inputs or host membership changed; review again")

    was_complete = completed.exists()
    pending_cleanup = was_complete and (
        attributable or completed.with_suffix(".json.owner").exists()
    )
    if not dry_run and (
        pending_cleanup or (not was_complete and (not present or (attempted and attributable)))
    ):
        evidence = {
            "main_receipt": receipt_file,
            "selection": token,
            "owner": owner["identity"],
            "path": result["path"],
            "content_digest": hashlib.sha256(candidate.encode()).hexdigest(),
        }
        publication.publish(
            base,
            path,
            candidate.encode(),
            store,
            pairs.digest(evidence),
            evidence,
            revalidate=verify_source,
        )
        result["published"] = not was_complete
    if not dry_run and path.is_file():
        readback = host(base, project_path, "mind", "show", mind)
        result["bindings"] = (
            "prompt_verified"
            if readback["identity"] == owner["identity"]
            and readback["outputs"] == owner["outputs"]
            and publication.file_identity(main.stat())
            == receipt["publication_identity"]
            and hashlib.sha256(state.read_regular(base, main)).hexdigest()
            == receipt["content_token"]
            and readback["roles"].get("prompt") == relative
            else "pending_host_readback"
        )
    return Result(result)
