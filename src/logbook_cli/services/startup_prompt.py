"""Create-once startup publication for host-registered outputs and Articles."""

import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path

from logbook_cli import execution, state, unified
from logbook_cli.document import EXIT_REFUSED, LbError, root_path
from logbook_cli.render import json_output
from logbook_cli.repository import markdown_document
from logbook_cli.services import workflow_pairs as pairs
from logbook_cli.services import workflow_publication as publication
from logbook_cli.services import workflows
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
            "mf host identity unavailable; inspect the selected project or index",
            EXIT_REFUSED,
        ) from exc


def fingerprint(base, path, *, private=False, absent=False):
    try:
        with state.open_regular(base, path) as source:
            info = os.fstat(source.fileno())
            if private and (
                info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077
                or info.st_nlink != 1
            ):
                pairs.refuse(
                    "original receipt must be a private, singly linked regular file"
                )
            return publication.file_identity(info), source.read()
    except FileNotFoundError as exc:
        if absent and not os.path.lexists(path):
            return None, b""
        raise LbError(
            "startup evidence file is missing: " + path.name, EXIT_REFUSED
        ) from exc
    except OSError as exc:
        raise LbError(
            "startup requires a physical regular file: " + path.name, EXIT_REFUSED
        ) from exc


def physical(base, path):
    try:
        return path.is_relative_to(base) and path.resolve() == path
    except (OSError, RuntimeError, ValueError):
        return False


def prove_receipt(
    base, main, name, saved, store, rendered, docs_only, *, managed_replay=False
):
    if not docs_only and saved != publication.receipt_path(base, main, store):
        pairs.refuse("requires the original owner-private publication receipt")
    source = fingerprint(base, saved, private=docs_only)
    main_source = fingerprint(base, main)
    try:
        receipt = state.decode_json(source[1])
        if not isinstance(receipt, dict):
            raise ValueError
    except (ValueError, UnicodeError) as exc:
        raise LbError("invalid original publication receipt", EXIT_REFUSED) from exc
    selection = {**rendered["selection"], "main": main.relative_to(base).as_posix()}
    content_token = hashlib.sha256(main_source[1]).hexdigest()
    if (
        receipt.get("dry_run") is not False
        or receipt.get("path") != selection["main"]
        or receipt.get("provenance") != rendered["provenance"]
        or (not managed_replay and content_token != rendered["content_token"])
    ):
        pairs.refuse("original successful creation receipt and unchanged main required")
    if docs_only:
        expected = {
            "path": selection["main"],
            "dry_run": False,
            "content": None,
            "provenance": rendered["provenance"],
            "initialization_required": True,
            "bindings": "pending",
            "managed_workflow_complete": False,
            "next": workflows.CREATION_NEXT,
        }
        receipt_path = workflows.RECEIPT_TEMPLATE_PATH.fullmatch(
            rendered["provenance"]["workflow"]
        )
        if (
            not receipt_path
            or receipt_path[1] != name
            or len(selection["chain"]) != 1
            or selection["chain"][0]["path"] != selection["chain"][0]["resolved"]
        ):
            pairs.refuse(
                "docs-only continuation requires the original successful receipt and canonical workflow name"
            )
        if source[1] != json_output(expected).encode("utf-8"):
            pairs.refuse(
                "docs-only receipt must match the original CLI JSON stdout bytes"
            )
        selection.update(
            version=1,
            source="docs-only-continuation",
            original_receipt_sha256=hashlib.sha256(source[1]).hexdigest(),
        )
    elif (
        receipt.get("selection") != selection
        or receipt.get("content_token") != rendered["content_token"]
        or (
            not managed_replay and receipt.get("publication_identity") != main_source[0]
        )
    ):
        pairs.refuse(
            "original successful pair create receipt and unchanged new main required"
        )
    return source, main_source, selection


def managed_owner(base, project, main, mind, layout):
    if Path(mind).name != mind or mind in {"", ".", ".."}:
        pairs.refuse("expected a registered mind name")
    owner = host(base, project, "mind", "show", mind)
    outputs = [item for item in owner["outputs"] if project / item["path"] == main]
    if (
        owner["name"] != mind
        or len(outputs) != 1
        or outputs[0]["mind_identity"] != owner["identity"]
    ):
        pairs.refuse("main must be one host-resolved output of the requested mind")
    prompt = f"prompts/{mind}.md" if layout == "category" else f"{mind}/prompt.md"
    thinking = f"thinking/{mind}.md" if layout == "category" else f"{mind}/thinking.md"
    members = host(base, project, "mind", "list")["minds"]
    if [r["identity"] for r in members if r["name"].casefold() == mind.casefold()] != [
        owner["identity"]
    ]:
        pairs.refuse("ambiguous host mind identity")
    for member in members:
        if member["identity"] != owner["identity"] and (
            {prompt, thinking}.intersection(member["roles"].values())
            or any(project / item["path"] == main for item in member["outputs"])
        ):
            pairs.refuse("host output or startup role has multiple owners")
    for role, expected in (("prompt", prompt), ("thinking", thinking)):
        if owner["roles"].get(role) not in {None, expected}:
            pairs.refuse(f"conflicting host {role} identity")
    return owner, members, prompt, thinking


def article_owner(base, project, main, selector):
    canonical = state.project_relative_path(project, selector, "--mind")
    if canonical != main or not physical(project, canonical):
        pairs.refuse(
            "legacy startup requires the exact canonical Article path of the main"
        )
    project_ref = project.relative_to(base).as_posix()
    registration = host(base, project, "project", "show", project_ref)
    if registration.get("identity") != project_ref:
        pairs.refuse("legacy Article project is not registered at the selected path")
    article = host(base, project, "article", "show", selector)
    rows = host(base, project, "article", "list")["articles"]
    matched = [r for r in rows if r["article_path"].casefold() == selector.casefold()]
    if (
        article.get("identity") != selector
        or article.get("article_path") != selector
        or len(matched) != 1
        or matched[0].get("identity") != selector
        or matched[0].get("article_present") is not True
        or matched[0].get("content_kind") != "single_file"
    ):
        pairs.refuse("main must be one registered legacy single-file Article")
    prompt = (article.get("prompt") or {}).get("path", f"prompts/{main.stem}.md")
    thinking = (article.get("thinking") or {}).get("path", f"thinking/{main.stem}.md")
    roles = {"prompt": prompt, "thinking": thinking}
    for role, location in roles.items():
        target = state.project_relative_path(project, location, role)
        expected_dir = "prompts" if role == "prompt" else "thinking"
        if target.parent != project / expected_dir or target.suffix != ".md":
            pairs.refuse("invalid legacy Article role location")
    if article.get("prompt") and article["prompt"].get("binding_status") != "bound":
        pairs.refuse("ambiguous legacy Article Prompt binding")
    for row in rows:
        if row["identity"] == selector:
            continue
        if Path(row["article_path"]).stem.casefold() == main.stem.casefold() or any(
            (row.get(role) or {}).get("path") == path for role, path in roles.items()
        ):
            pairs.refuse("legacy Article or companion has multiple owners")
    # Check pending index findings too. An unindexed Prompt can already claim the
    # Article even when the current host projection has no companion for it.
    scan = host(base, project, "article", "index", "--dry-run")
    for role, location in roles.items():
        plural = "prompts" if role == "prompt" else "thinking"
        changes = scan.get(plural, {})
        for item in changes.get("added", []):
            at_destination = item["path"] == location
            belongs_to_article = item.get("article") == selector
            if at_destination != belongs_to_article:
                pairs.refuse(f"unindexed {role} conflicts with legacy Article")
        if article.get(role) and location in changes.get("removed", []):
            pairs.refuse(f"stale legacy Article {role} binding")
    owner = {
        "identity": selector,
        "outputs": [{"path": selector}],
        "roles": {role: path for role, path in roles.items() if article.get(role)},
    }
    # Keep owner and path evidence stable across read-only host queries.
    return owner, [rows, scan.get("prompts"), scan.get("thinking")], prompt, thinking


def inspect_owner(base, project, main, selector):
    from ruamel.yaml import YAML, YAMLError

    try:
        config = YAML(typ="safe").load(fingerprint(base, project / "mind.yaml")[1])
        if not isinstance(config, dict):
            pairs.refuse("invalid host layout metadata")
        layout = config.get("content_layout")
        if "content_layout" not in config:
            return "article", article_owner(base, project, main, selector)
        if layout in {"category", "bundle"}:
            return layout, managed_owner(base, project, main, selector, layout)
        pairs.refuse("unsupported host content layout")
    except (KeyError, TypeError, ValueError, YAMLError) as exc:
        raise LbError(
            "invalid host layout or ownership metadata", EXIT_REFUSED
        ) from exc


def prompt_metadata(candidate):
    from ruamel.yaml import YAML, YAMLError

    if not candidate.startswith(("---\n", "---\r\n")):
        return {}
    match = re.match(r"\A---\r?\n(.*?)^---[ \t]*\r?\n", candidate, re.S | re.M)
    if not match:
        pairs.refuse("invalid Article Prompt front matter")
    try:
        data = YAML(typ="safe").load(match[1])
    except YAMLError as exc:
        raise LbError("invalid Article Prompt front matter", EXIT_REFUSED) from exc
    if not isinstance(data, dict) or (
        "mode" in data
        and data["mode"] not in (None, "editorial", "research", "decision-research")
    ):
        pairs.refuse(
            "Article Prompt front matter requires valid metadata and a supported mode"
        )
    return data


def article_prompt(candidate, article):
    metadata = prompt_metadata(candidate)
    if "article" in metadata:
        if metadata["article"] != article:
            pairs.refuse("Article Prompt front matter does not match the owner")
        return candidate
    header, line_break, body = candidate.partition("\n")
    binding = f"article: {json.dumps(article, ensure_ascii=False)}"
    if header == "---\r":
        return "---\r\n" + binding + "\r\n" + body
    return (
        "---\n"
        + binding
        + "\n"
        + (body if header == "---" and line_break else "---\n\n" + candidate)
    )


def initialize(
    root,
    name,
    inputs,
    token,
    log,
    receipt_file,
    project,
    mind,
    preview,
    dry_run,
    docs_only=False,
):
    base = root_path(root)
    main = base / log
    project_path = base / project
    saved = base / receipt_file
    if (
        not all(physical(base, path) for path in (main, project_path, saved))
        or state.project(main, base) != project_path
        or not main.is_relative_to(project_path)
    ):
        pairs.refuse(
            "startup requires a physical in-root project, main and original receipt"
        )
    store = publication.private_store(base, saved.parent)
    with legacy_document_lock(base, project_path, shared=True):
        return _inspect_and_publish(
            base,
            main,
            name,
            inputs,
            token,
            saved,
            store,
            project_path,
            mind,
            preview,
            dry_run,
            docs_only,
            receipt_file,
        )


def _inspect_and_publish(
    base,
    main,
    name,
    inputs,
    token,
    saved,
    store,
    project,
    mind,
    preview,
    dry_run,
    docs_only,
    receipt_file,
):
    rendered = pairs.render(str(base), name, inputs, token).value
    membership = inspect_owner(base, project, main, mind)
    layout, (owner, _, relative, thinking) = membership
    path = project / relative
    companion = project / thinking
    related = {
        main,
        path,
        companion,
        *(project / item["path"] for item in owner["outputs"]),
    }
    if not all(
        physical(project, item) and state.project(item, base) == project
        for item in related
    ):
        pairs.refuse("unsafe host membership")
    if (
        not path.parent.is_dir()
        or store in path.parents
        or path.parent.stat().st_dev != store.stat().st_dev
    ):
        pairs.refuse(
            "startup destination requires an approved parent on the recovery filesystem"
        )
    present, current = fingerprint(base, path, absent=True)
    thinking_source = fingerprint(base, companion, absent=True)
    bound = [(item, *unified.locate(base, item)) for item in related]
    if any(
        execution.find_legacy(base, item, include_thinking=True)[0] for item in related
    ):
        if layout == "article":
            pairs.refuse("existing legacy Run binding requires explicit reconciliation")
        bound.append((path, True, None))
    occupied = [(item, found, run) for item, found, run in bound if found]
    # A registered managed Run can have progressed since creation. Its startup
    # readback still checks the original pair but never enters the publisher.
    managed_replay = (
        bool(occupied) and layout in {"category", "bundle"} and not docs_only
    )
    receipt_source, main_source, selection = prove_receipt(
        base,
        main,
        name,
        saved,
        store,
        rendered,
        docs_only,
        managed_replay=managed_replay,
    )
    candidate = rendered["startup_prompt"]
    try:
        current_text = current.decode()
    except UnicodeError as exc:
        raise LbError("existing Prompt must be readable UTF-8", EXIT_REFUSED) from exc
    if managed_replay:
        return Result(
            {
                "path": str(path.relative_to(base)),
                "mind": owner["identity"],
                "action": "preserve",
                "dry_run": dry_run,
                "published": False,
                "bindings": "pending_host_readback",
                "diff": pairs.difference_text(relative, current_text, candidate),
                "reason": "existing Run binding; compare its complete identity before continuation",
            }
        )
    completed = publication.receipt_path(base, path, store)
    staged, _ = fingerprint(base, completed.with_suffix(".stage"), absent=True)
    pending = completed.with_suffix(".intent")
    attributable = present is not None and staged == present
    completed_source, completed_data = fingerprint(base, completed, absent=True)
    was_complete = completed_source is not None
    if present is None or attributable:
        if not all(
            os.access(directory, os.W_OK | os.X_OK)
            for directory in (store, path.parent)
        ):
            pairs.refuse(
                "startup publication requires writable recovery and destination directories"
            )
    if layout == "article":
        candidate = article_prompt(candidate, mind)
        # The host has no binding before indexing. Only our own completed or
        # interrupted publication can account for a file at the proposed path.
        if (
            owner["roles"].get("prompt") is None
            and present is not None
            and not was_complete
            and not attributable
        ):
            pairs.refuse("existing Prompt has no verified Article binding")
        if owner["roles"].get("prompt") is not None and (
            present is None or prompt_metadata(current_text).get("article") != mind
        ):
            pairs.refuse(
                "existing Prompt bytes do not match the verified Article binding"
            )

    evidence = {
        "main_receipt": str(saved.relative_to(base)) if docs_only else receipt_file,
        "selection": selection if docs_only else token,
        "owner": owner["identity"],
        "path": str(path.relative_to(base)),
        "content_digest": hashlib.sha256(candidate.encode()).hexdigest(),
    }
    intent = pairs.digest(evidence)
    pending_source, pending_data = fingerprint(base, pending, absent=True)
    if pending_source is not None and pending_data != json.dumps(intent).encode():
        pairs.refuse("conflicting original intent for startup destination")
    if was_complete:
        try:
            prior = state.decode_json(completed_data)
        except ValueError as exc:
            raise LbError("invalid completed startup receipt", EXIT_REFUSED) from exc
        if (
            present is None
            or not isinstance(prior, dict)
            or prior.get("publication_identity") != present
            or (docs_only and prior.get("selection") != selection)
            or (
                layout == "article"
                and owner["roles"].get("prompt") is None
                and prior.get("content_digest") != hashlib.sha256(current).hexdigest()
            )
        ):
            pairs.refuse(
                "completed Prompt publication conflicts with the current file or receipt"
            )

    if docs_only and thinking_source[0] is not None:
        document = markdown_document(thinking_source[1], companion, base)
        prior_provenance = workflows.read_creation_provenance(document)
        prior_selection = pairs.read_selection(document)
        if (
            (prior_provenance is not None or occupied)
            and prior_provenance != rendered["provenance"]
        ) or (
            (prior_selection is not None or occupied) and prior_selection != selection
        ):
            pairs.refuse(
                "existing Thinking has conflicting workflow provenance or continuation selection"
            )
    if occupied and layout == "article":
        paths = sorted(
            item.relative_to(project).as_posix() for item in (main, path, companion)
        )
        if (
            len(occupied) != 3
            or len({found for _, found, _ in occupied}) != 1
            or any(
                run["identity"]["log_path"] != main.relative_to(project).as_posix()
                or run["identity"]["document_paths"] != paths
                for _, _, run in occupied
            )
            or owner["roles"] != {"prompt": relative, "thinking": thinking}
            or present is None
            or thinking_source[0] is None
        ):
            pairs.refuse(
                "existing Run does not match the Article and both companion bindings"
            )

    result = {
        "path": evidence["path"],
        "mind": owner["identity"],
        "diff": pairs.difference_text(relative, current_text, candidate),
        "action": "preserve" if present is not None or occupied else "create",
        "dry_run": dry_run,
        "published": False,
        "bindings": "pending_host_readback",
    }
    if docs_only:
        result["selection"] = selection
    if occupied:
        result["reason"] = (
            "existing Run binding; compare its complete identity before continuation"
        )
        if layout == "article":
            result["bindings"] = "prompt_verified"
            result["run_id"] = occupied[0][2]["identity"]["run_id"]
        return Result(result)

    manifest = [
        str(base),
        str(saved),
        receipt_source[0],
        hashlib.sha256(receipt_source[1]).hexdigest(),
        main_source[0],
        selection,
        rendered["render_input"],
        membership,
        result["path"],
        present,
        hashlib.sha256(current).hexdigest(),
        thinking_source[0],
        hashlib.sha256(thinking_source[1]).hexdigest(),
        candidate,
    ]
    result["preview_token"] = pairs.check_preview(manifest, preview, dry_run)

    def verify_source():
        publication.private_store(base, store)
        if (
            fingerprint(base, saved, private=docs_only) != receipt_source
            or fingerprint(base, main) != main_source
            or fingerprint(base, companion, absent=True) != thinking_source
            or fingerprint(base, path, absent=True) != (present, current)
            or inspect_owner(base, project, main, mind) != membership
            or pairs.render(str(base), name, inputs, token).value != rendered
        ):
            pairs.refuse("startup inputs or host membership changed; review again")

    pending_cleanup = was_complete and (
        attributable or completed.with_suffix(".json.owner").exists()
    )
    if not dry_run and (
        pending_cleanup or (not was_complete and (present is None or attributable))
    ):
        publication.publish(
            base,
            path,
            candidate.encode(),
            store,
            intent,
            evidence,
            revalidate=verify_source,
        )
        result["published"] = not was_complete
    if not dry_run and path.is_file():
        _, (readback, _, _, _) = inspect_owner(base, project, main, mind)
        if (
            readback["identity"] == owner["identity"]
            and readback["outputs"] == owner["outputs"]
            and fingerprint(base, main) == main_source
            and readback["roles"].get("prompt") == relative
        ):
            result["bindings"] = "prompt_verified"
    return Result(result)


def instance_owner(base, main):
    """Resolve registered companions without running any publisher."""
    from ruamel.yaml import YAML, YAMLError

    project = state.project(main, base)
    if not (project / "mind.yaml").is_file():
        return None
    try:
        config = YAML(typ="safe").load(fingerprint(base, project / "mind.yaml")[1])
        selector = main.relative_to(project).as_posix()
        if "content_layout" in config:
            matches = [r["name"] for r in host(base, project, "mind", "list")["minds"]
                       if any(project / o["path"] == main for o in r["outputs"])]
            if len(matches) != 1:
                pairs.refuse("verify output ownership")
            selector = matches[0]
        layout, (owner, _, prompt, thinking) = inspect_owner(base, project, main, selector)
        paths = (project / prompt, project / thinking)
        if any(not physical(project, p) or state.project(p, base) != project for p in paths):
            pairs.refuse("unsafe companion")
        indexed = all(owner.get(key) if layout == "article" else owner["roles"].get(key)
                      for key in ("prompt", "thinking"))
        return paths, indexed, selector if layout == "article" else None
    except (KeyError, TypeError, ValueError, YAMLError) as exc:
        raise LbError("verify output ownership", EXIT_REFUSED) from exc
