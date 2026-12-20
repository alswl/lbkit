"""Resolve logical workflow selection independently of its structural source."""

import difflib
import hashlib
import json
import re

from ruamel.yaml import YAML, YAMLError

from logbook_cli import state, task_identity, unified
from logbook_cli.document import EXIT_REFUSED, LbError, root_path, safe_path
from logbook_cli.format import skill_chain
from logbook_cli.models import Field, TaskState
from logbook_cli.repository import markdown_document
from logbook_cli.services import dependencies, skill_capabilities, workflows
from logbook_cli.services.common import Result, load


def refuse(message):
    raise LbError(message, EXIT_REFUSED)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def parent(text):
    if not text.startswith("---\n"):
        return None
    parts = re.split(r"(?m)^---\s*$", text, maxsplit=2)
    if len(parts) != 3:
        refuse("unterminated workflow front matter")
    try:
        header = YAML(typ="safe").load(parts[1])
    except (ValueError, YAMLError) as exc:
        raise LbError("invalid workflow front matter", EXIT_REFUSED) from exc
    if not isinstance(header, dict) or "parent" not in header:
        return None
    name = header["parent"]
    if not isinstance(name, str) or not re.fullmatch(workflows.WORKFLOW_NAME, name):
        refuse("parent must be one local workflow name")
    if re.search(r"(?m)^## (Run-instance template|运行实例模板)", parts[2]):
        refuse("a parent declaration cannot also define structural docs")
    return name


def resolve(root, name):
    base = root_path(root)
    member = name
    chain = []
    seen = set()
    while True:
        if not re.fullmatch(workflows.WORKFLOW_NAME, member) or member in seen:
            refuse("invalid or cyclic parent: " + member)
        seen.add(member)
        directory = base / "workflows" / member / "docs"
        if not directory.resolve().is_relative_to(base / "workflows"):
            refuse("untrusted workflow directory")
        candidates = []
        for path in sorted(directory.glob("*.md")):
            resolved = safe_path(base, str(path))
            text = resolved.read_text()
            inherited = parent(text)
            if inherited or re.search(
                r"(?m)^## (Run-instance template|运行实例模板)", text
            ):
                candidates.append((path, resolved, inherited))
        if len(candidates) != 1:
            refuse(f"{member} requires one structural source or parent declaration")
        path, resolved, inherited = candidates[0]
        rel = resolved.relative_to(base).as_posix()
        match = workflows.RECEIPT_TEMPLATE_PATH.fullmatch(rel)
        if not match:
            refuse("structural source outside a workflow docs directory")
        doc = load(root, rel)
        chain.append(
            {
                "name": member,
                "path": path.relative_to(base).as_posix(),
                "resolved": rel,
                "links": {
                    str(p.relative_to(base)): str(p.readlink())
                    for p in (directory.parent, directory, path)
                    if p.is_symlink()
                },
                "digest": doc.token,
                "status": workflows.lifecycle(doc),
            }
        )
        if match[1] != member:
            member = match[1]
        elif inherited:
            member = inherited
        else:
            return doc, chain


def static_findings(doc):
    body = workflows.section(doc.text)
    blocks = re.findall(r"(?ms)^```(?:md|markdown)\s*\n(.*?)^```\s*$", body)
    candidate = markdown_document("\n".join(blocks).encode(), doc.path, doc.root)
    findings = []
    unbound = None
    try:
        bindings = task_identity.bindings(candidate)
        identified = {task.line for task, _, _ in bindings.values()}
        for stage in candidate.stages:
            for task in stage.tasks:
                if task.line not in identified and task_identity.dependencies(task):
                    unbound = task
                    refuse(f"dependency at body line {task.line} has no task ID")
        graph = dependencies.effective(candidate)
        dependencies.validate(graph)
        findings.append(
            {
                "kind": "dependencies",
                "status": "pass" if graph else "unknown",
                "graph": graph,
            }
        )
    except dependencies.GraphError as exc:
        owners = [bindings[key][0] for key in exc.owners]
        for owner in owners:
            findings.append({
                "kind": "dependencies", "status": "invalid", "detail": exc.message,
                "task": owner.text, "stage": owner.stage, "body_line": owner.line,
            })
    except LbError as exc:
        finding = {"kind": "dependencies", "status": "invalid", "detail": exc.message}
        if unbound is not None:
            finding.update(task=unbound.text, stage=unbound.stage, body_line=unbound.line)
        findings.append(finding)
    for stage in candidate.stages:
        for line in stage.unknown_task_lines:
            findings.append(
                {
                    "kind": "task",
                    "stage": stage.title,
                    "body_line": line,
                    "status": "invalid",
                    "detail": "unrecognized task or gate",
                }
            )
        for task in stage.tasks:
            if task.human:
                gate = {
                    "kind": "human_gate",
                    "body_line": task.line,
                    "stage": stage.title,
                    "task": task.text,
                    "status": "skipped"
                    if task.status is TaskState.SKIPPED and task.settled
                    else "pending",
                }
                for annotation in task.annotations:
                    if annotation.kind is Field.STATUS and re.fullmatch(
                        r"🔀\s*可越过\s*[:：]\s*", annotation.value
                    ):
                        gate.update(
                            status="invalid",
                            annotation_line=annotation.line,
                            detail="human gate bypass annotation requires a reason",
                        )
                        break
                findings.append(gate)
            for field in task.annotations:
                if field.kind is Field.SKILLS:
                    skills = skill_chain(field.value)
                    for issue in skills.diagnostics:
                        findings.append(
                            {"kind": "skill", "status": "invalid", "detail": issue}
                        )
                    for name in skills.names:
                        try:
                            item = skill_capabilities.definition(str(doc.root), name)
                            status = (
                                "pass" if item["status"] == "available" else "invalid"
                            )
                            evidence = item["definition_digest"]
                        except skill_capabilities.MissingDefinition as exc:
                            status, evidence = "pending_verification", exc.message
                        except LbError as exc:
                            status, evidence = "invalid", exc.message
                        findings.append(
                            {
                                "kind": "skill",
                                "name": name,
                                "body_line": field.line,
                                "task": task.text,
                                "status": status,
                                "evidence": evidence,
                            }
                        )
    return findings


def inspect(root, name):
    base = root_path(root)
    try:
        doc, chain = resolve(root, name)
    except (LbError, RuntimeError, UnicodeError) as exc:
        return {
            "name": name,
            "chain": [],
            "issues": [str(exc)],
            "contract_valid": False,
            "version_token": None,
            "prompt_candidates": [],
        }
    directory = base / "workflows" / name / "prompts"
    paths = sorted(directory.glob("*.md")) if directory.resolve() == directory else []
    result = workflows.inspect_document(doc, name)
    result.update(
        chain=chain,
        docs=doc.text,
        docs_token=doc.token,
        prompt=None,
        prompt_candidates=[p.relative_to(base).as_posix() for p in paths],
    )
    if len(paths) != 1 or paths[0].is_symlink() or paths[0].stat().st_nlink != 1:
        result["issues"].append("requires one unshared local startup prompt")
    else:
        path = safe_path(base, str(paths[0]))
        raw = path.read_bytes()
        result.update(
            prompt=raw.decode(),
            prompt_path=path.relative_to(base).as_posix(),
            prompt_digest=hashlib.sha256(raw).hexdigest(),
        )
    findings = static_findings(doc)
    result["findings"] = findings
    result["issues"].extend(str(f) for f in findings if f["status"] == "invalid")
    result["contract_valid"] = not result["issues"]
    result["version_token"] = digest(result) if result["contract_valid"] else None
    return result


def render(root, name, inputs, token):
    info = inspect(root, name)
    if not info["contract_valid"] or token != info["version_token"]:
        refuse("invalid or changed workflow pair; reread show --pair")
    source = info["chain"][-1]["name"]
    base = root_path(root)
    input_path = safe_path(base, inputs)
    raw_inputs = input_path.read_bytes()
    result = workflows.render(
        root, source, inputs, info["docs_token"], input_bytes=raw_inputs
    ).value
    result["render_input"] = {
        "path": input_path.relative_to(base).as_posix(),
        "digest": hashlib.sha256(raw_inputs).hexdigest(),
    }
    slots = result["provenance"]["inputs"]
    values = {
        **slots["rulings"],
        "DATE": slots["date"],
        "WORKDIRS": slots["working_directories"],
    }

    def substitute(match):
        if match[1] not in values:
            refuse("missing prompt slot: " + match[1])
        return values[match[1]]

    result["startup_prompt"] = re.sub(r"<([^<>\n]+)>", substitute, info["prompt"])
    result["selection"] = {
        key: info[key]
        for key in ("name", "chain", "prompt_path", "prompt_digest", "version_token")
    }
    result["selection"]["provenance_digest"] = digest(result["provenance"])
    return Result(result)


def difference_text(path, old, new):
    return "".join(
        difflib.unified_diff(
            old.splitlines(True),
            new.splitlines(True),
            fromfile=path,
            tofile=path + " (proposed)",
        )
    )


def guard_structural_write(base, target):
    """A docs-only token cannot authorize an alias or descendant's shared effect."""
    catalog = base / "workflows"
    if (
        target.parent.name == "docs"
        and target.parent.parent.parent.name == "workflows"
        and target.parent.parent.parent != catalog
    ):
        refuse("structural maintenance requires the workflow catalog root")
    if not target.is_relative_to(catalog):
        return
    for member in catalog.iterdir():
        if not member.is_dir():
            continue
        directory = member / "docs"
        if directory.resolve() == target.parent and directory != target.parent:
            refuse("shared workflow docs directory; review affected aliases")
        for path in directory.glob("*.md"):
            if path.resolve() == target and path != target:
                refuse("shared workflow docs target; review affected aliases")
            # Every transitive descendant reaches its source through a direct
            # edge. Detect that edge under the writer lock without loading a
            # document (the legacy loader takes its own shared lock).
            inherited = parent(safe_path(base, str(path)).read_text())
            if path != target and inherited == target.parent.parent.name:
                refuse("shared structural source; review affected descendants")


def check_preview(manifest, expected, dry_run):
    token = digest(manifest)
    if not dry_run and expected != token:
        refuse("missing or stale --expect-preview; review a fresh dry run")
    return token


def impact(root, target):
    base = root_path(root)
    names, gaps = [], []
    for member in sorted((base / "workflows").iterdir()):
        if not member.is_dir():
            continue
        try:
            _, chain = resolve(root, member.name)
        except (LbError, OSError, ValueError) as exc:
            gaps.append({"name": member.name, "reason": str(exc)})
            continue
        if any(base / item["resolved"] == target for item in chain):
            names.append(member.name)
    return names, gaps


def update(root, name, component, content_file, token, dry_run, preview):
    info = inspect(root, name)
    if not token or token != info["version_token"]:
        refuse("invalid pair or stale version")
    base = root_path(root)
    path = info["chain"][0]["path"] if component == "docs" else info["prompt_path"]
    target = safe_path(base, path)
    candidate_file = safe_path(base, content_file)
    reviewed = candidate_file.read_bytes()
    content = reviewed.decode()
    names, gaps = impact(root, target) if component == "docs" else ([name], [])
    result = {
        "component": component,
        "path": path,
        "resolved": str(target.relative_to(base)),
        "affected": names,
        "unknown_impact": gaps,
        "instances_modified": False,
        "diff": difference_text(path, target.read_text(), content),
    }
    result["preview_token"] = check_preview(
        [str(base), name, token, str(candidate_file), content, result], preview, dry_run
    )
    if component == "docs" and names == [name] and not gaps and path == info["path"]:
        change = workflows.replace_template(
            root,
            name,
            content_file,
            info["docs_token"],
            dry_run,
            reviewed_bytes=reviewed,
        )
        result.update(
            action="update",
            dry_run=dry_run,
            version_token=change.value["version_token"],
        )
        return Result(result)
    result["action"] = "preserve"
    return Result(result)


def read_selection(doc):
    lines = list(workflows.visible_lines(doc.lines))
    headings = [
        (i, line.strip()) for i, line in lines if re.match(r"^ {0,3}#{1,2}\s", line)
    ]
    matches = [
        i for i, (_, line) in enumerate(headings) if line == "## Workflow selection"
    ]
    if not matches:
        return None
    if len(matches) != 1:
        refuse("ambiguous workflow selection")
    i = matches[0]
    end = headings[i + 1][0] if i + 1 < len(headings) else len(doc.lines)
    section = "".join(doc.lines[headings[i][0] + 1 : end]).strip()
    match = re.fullmatch(r"```json\s*\n(.*?)\n```", section, re.S)
    if not match:
        refuse("invalid workflow selection")
    from logbook_cli.state import decode_json

    try:
        selection = decode_json(match[1].encode())
    except ValueError as exc:
        raise LbError("invalid workflow selection JSON", EXIT_REFUSED) from exc
    if not isinstance(selection, dict):
        refuse("invalid workflow selection")
    if {"source", "version", "original_receipt_sha256"}.intersection(selection) and (
        type(selection.get("version")) is not int
        or selection.get("version") != 1
        or selection.get("source") != "docs-only-continuation"
        or not isinstance(selection.get("original_receipt_sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", selection["original_receipt_sha256"])
    ):
        refuse("invalid docs-only continuation selection attribution")
    return selection


def difference(root, log):
    doc = load(root, log)
    pinned = workflows.read_creation_provenance(doc) if doc.unified_state_path else None
    selection = read_selection(doc) if pinned else None
    if selection is None:
        result = workflows.difference(root, log)
        result.value["selection"] = None
        return result
    if (
        selection.get("provenance_digest") != digest(pinned)
        or not isinstance(selection.get("name"), str)
        or not isinstance(selection.get("chain"), list)
    ):
        refuse("selection does not identify the original receipt")
    if selection.get("source") == "docs-only-continuation":
        template = workflows.RECEIPT_TEMPLATE_PATH.fullmatch(pinned["workflow"])
        chain = selection["chain"]
        if (
            not template or template[1] != selection["name"]
            or len(chain) != 1 or not isinstance(chain[0], dict)
            or chain[0].get("path") != pinned["workflow"]
            or chain[0].get("resolved") != pinned["workflow"]
        ):
            refuse("docs-only selection does not match the canonical original template")
    _, run = unified.locate(doc.root, doc.path, required=True)
    bound_main = state.project(doc.path, doc.root) / run["identity"]["log_path"]
    if selection.get("main") != bound_main.relative_to(doc.root).as_posix():
        refuse("selection belongs to a different main document")
    result = {
        "pinned": pinned,
        "selection": selection,
        "changed": None,
        "instance_modified": False,
    }
    try:
        current = load(root, pinned["workflow"])
        if current.path.relative_to(doc.root).as_posix() != pinned["workflow"]:
            refuse("pinned docs path changed identity")
        result.update(
            current_digest=current.token,
            changed=current.token != pinned["template_digest"],
        )
    except LbError as exc:
        result["docs_comparison_gap"] = exc.message
    try:
        info = inspect(root, selection["name"])
        if not info["contract_valid"]:
            refuse("; ".join(info["issues"]))
        result.update(
            chain_changed=info["chain"] != selection["chain"],
            prompt_changed=info.get("prompt_digest") != selection.get("prompt_digest"),
        )
    except LbError as exc:
        result["comparison_gap"] = exc.message
    return Result(result)


def instance_preview(root, name, inputs):
    """Resolve the three slots against one checked logical pair."""
    info = inspect(root, name)
    if not info["chain"]:
        raise LbError("workflow not found", 3)
    return render(root, name, inputs, info["version_token"]).value
