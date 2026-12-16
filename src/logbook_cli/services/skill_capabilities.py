"""Skill definitions, local readiness and attributed usage are separate facts."""

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

from logbook_cli import records, state, task_identity
from logbook_cli.document import (
    EXIT_REFUSED,
    EXIT_USAGE,
    LbError,
    root_path,
    safe_path,
    workdirs,
)
from logbook_cli.format import skill_chain
from logbook_cli.models import Field
from logbook_cli.services import dispatches
from logbook_cli.services.common import Result, save


class MissingDefinition(LbError):
    """Neither repository-local definition exists."""


def definition(root, name, *, physical=False):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
        raise LbError("skill NAME must be a local skill directory name", EXIT_USAGE)
    base = root_path(root)
    for directory in (".agents/skills", "skills"):
        candidate = base / directory / name / "SKILL.md"
        try:
            if physical:
                path = candidate
                try:
                    data = state.read_regular(base, path)
                except FileNotFoundError:
                    continue
            else:
                resolved = candidate.resolve()
                if not resolved.is_relative_to(base):
                    raise LbError("skill definition escapes its repository", EXIT_REFUSED)
                try:
                    candidate.lstat()
                except FileNotFoundError:
                    if any(
                        parent.is_symlink() and not parent.exists()
                        for parent in candidate.parents if parent.is_relative_to(base)
                    ):
                        raise LbError("skill definition directory is a dangling link", EXIT_REFUSED)
                    continue
                path = safe_path(base, str(candidate))
                data = state.read_regular(base, path)
            # Match text-mode universal newlines without changing the digest bytes.
            text = data.decode().replace("\r\n", "\n").replace("\r", "\n")
            block = re.match(r"\A---\n(.*?)^---[ \t]*(?:\n|$)", text, re.S | re.M)
            header = block[1] if block else ""
            version = re.search(r"(?m)^version:\s*(.+)$", header)
            status = re.search(
                r"(?m)^status:\s*(available|deprecated|retired)\s*$", header
            )
            if (text.startswith("---\n") and not block) or (
                re.search(r"(?m)^status\s*:", header) and not status
            ):
                raise LbError("invalid skill definition front matter", EXIT_REFUSED)
            return {
                "name": name,
                "path": str(path.relative_to(base)),
                "definition_digest": hashlib.sha256(data).hexdigest(),
                "version": version[1] if version else None,
                "status": status[1] if status else "available",
                "content": text,
            }
        except (OSError, RuntimeError, UnicodeError) as exc:
            raise LbError("skill definition is not a readable regular file", EXIT_REFUSED) from exc
    raise MissingDefinition(
        "local skill definition not found; no global skill stores scanned", EXIT_REFUSED
    )


def task_external_skills(root, task):
    missing = set()
    for annotation in task.annotations:
        if annotation.kind != Field.SKILLS:
            continue
        chain = skill_chain(annotation.value)
        if chain.diagnostics:
            raise LbError("invalid Task skill reference: " + chain.diagnostics[0], EXIT_REFUSED)
        for name in chain.names:
            try:
                item = definition(root, name)
            except MissingDefinition:
                missing.add(name)
                continue
            if item["status"] != "available":
                raise LbError(f"Task skill {name} is {item['status']}", EXIT_REFUSED)
    return sorted(missing)


def approved_execution_directory(doc, task, binding):
    context = binding.get("work_context", {})
    cwd = context.get("working_directory")
    repo_ref = context.get("repository_ref")
    registered = {
        row["path"]
        for group in workdirs(doc)
        if (group["machine_name"] or "local") == binding["machine"]
        for row in group["paths"]
    }
    if (
        not isinstance(cwd, str)
        or not PurePosixPath(cwd).is_absolute()
        or PurePosixPath(cwd).as_posix() != cwd
        or ".." in PurePosixPath(cwd).parts
        or cwd not in registered
    ):
        raise LbError("execution cwd is not a registered directory on this machine", EXIT_REFUSED)
    if len(task.repositories) != 1 or not isinstance(repo_ref, str):
        raise LbError("execution repository does not match the Task owner", EXIT_REFUSED)
    owner = task.repositories[0]
    worktree = PurePosixPath(cwd)
    if repo_ref == owner:
        candidates = [item for item in (worktree, *worktree.parents) if item.name == owner]
        if len(candidates) == 1:
            return cwd, candidates[0].as_posix()
    repo = PurePosixPath(repo_ref)
    if (
        repo.is_absolute() and repo.name == owner
        and repo.as_posix() == repo_ref and ".." not in repo.parts
        and (repo_ref in registered or worktree.is_relative_to(repo))
    ):
        return cwd, repo_ref
    raise LbError("execution repository does not match the Task owner and registered directories", EXIT_REFUSED)


def execution_definitions(root, repository, names):
    """Verify the exact physical Git worktree from the recipient launcher."""
    base = Path(root)
    try:
        if not base.is_absolute() or base.resolve(strict=True) != base:
            raise ValueError
        git = subprocess.run(
            ["git", "-C", str(base), "rev-parse", "--path-format=absolute",
             "--show-toplevel", "--git-common-dir"],
            env={key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
            check=True, capture_output=True, text=True, timeout=5,
        )
        top, common = map(Path, git.stdout.splitlines())
        approved = Path(repository)
        if (
            top != base or common.name != ".git"
            or common.resolve(strict=True) != common
            or not approved.is_absolute() or common.parent != approved
        ):
            raise ValueError
        identities = {key: os.stat(path) for key, path in (("worktree", base), ("repository", common))}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        raise LbError("execution cwd does not prove the approved Git repository identity", EXIT_REFUSED) from exc
    verified = []
    for name in names:
        item = definition(str(base), name, physical=True)
        if item["status"] != "available":
            raise LbError(f"execution skill {name} is {item['status']}", EXIT_REFUSED)
        verified.append({key: item[key] for key in ("name", "path", "definition_digest", "status")})
    return {
        "repository": repository, "cwd": str(base), "verified": verified,
        "identity": {
            key: {"device": info.st_dev, "inode": info.st_ino}
            for key, info in identities.items()
        },
    }


def catalog(root):
    base = root_path(root)
    names = set()
    for directory in (base / ".agents/skills", base / "skills"):
        if directory.is_dir():
            names.update(
                p.name for p in directory.iterdir() if (p / "SKILL.md").is_file()
            )
    rows = []
    for name in sorted(names):
        try:
            item = definition(root, name)
            item.pop("content")
            rows.append(item)
        except LbError as exc:
            rows.append({"name": name, "status": "unknown", "reason": exc.message})
    return Result({"definitions": rows})


def readiness(root, name, commands):
    item = definition(root, name)
    checks = []
    for command in commands:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", command):
            raise LbError(
                "--command accepts an executable name, not shell code", EXIT_USAGE
            )
        checks.append(
            {"command": command, "installed": shutil.which(command) is not None}
        )
    return Result(
        {
            "name": name,
            "definition_digest": item["definition_digest"],
            "status": "missing-tool"
            if any(not c["installed"] for c in checks)
            else "unknown",
            "tools": checks,
            "authentication": "unknown",
            "coverage": "local executable discovery only; no authentication or business probe executed",
        }
    )


def usage(root, log, thinking):
    doc, target = dispatches.documents(root, log, thinking)
    rows = [
        r
        for _, r in records.read(target, "skill-usage", retained=True)
        if r.get("log") == str(doc.path.relative_to(doc.root))
    ]
    return Result(
        {
            "usage": rows,
            "version_token": target.token,
            "coverage": "attributed saved returns; declarations are not invocations and invocations are not effective adoption",
        }
    )


def validate_usage_payload(data):
    keys = {"id", "task_id", "skill", "state", "outcome", "basis", "at"}
    if not isinstance(data, dict) or set(data) != keys:
        raise ValueError(
            "usage input requires one JSON object with exactly: "
            + ", ".join(sorted(keys))
            + "; arrays/wrappers are not accepted. Record each return separately "
            "with the current Thinking token, then read back skill usage."
        )
    for key in keys:
        records.single_line(data[key], key)
    records.observed(data["at"])
    if data["state"] not in {"declared", "invoked", "observed"}:
        raise ValueError("usage state must be declared, invoked or observed")
    if data["outcome"] not in {"unknown", "effective", "ineffective", "failed"}:
        raise ValueError("invalid usage outcome")
    if data["state"] != "observed" and data["outcome"] != "unknown":
        raise ValueError("only an observed return can claim an outcome")


def record_usage(root, log, thinking, input_file, token, dry_run):
    doc, target = dispatches.documents(root, log, thinking)
    dispatches.guard(doc, target, token, False)
    try:
        data = json.loads(safe_path(doc.root, input_file, field="--input-file").read_text())
        validate_usage_payload(data)
    except (ValueError, TypeError) as exc:
        raise LbError(str(exc), EXIT_USAGE) from exc
    task_identity.lookup(doc, data["task_id"])
    prior = [
        r for _, r in records.read(target, "skill-usage") if r.get("id") == data["id"]
    ]
    if len(prior) > 1:
        raise LbError("duplicate usage ID", EXIT_REFUSED)
    if prior:
        old = prior[0]
        if any(old[k] != data[k] for k in ("task_id", "skill")) or old["log"] != str(
            doc.path.relative_to(doc.root)
        ):
            raise LbError("usage identity cannot be rebound", EXIT_REFUSED)
        order = {"declared": 0, "invoked": 1, "observed": 2}
        if order[data["state"]] < order[old["state"]]:
            raise LbError("usage cannot regress to a declaration", EXIT_REFUSED)
        digest = old["definition_digest"]
    else:
        digest = definition(root, data["skill"])["definition_digest"]
    value = {
        **data,
        "log": str(doc.path.relative_to(doc.root)),
        "definition_digest": digest,
    }
    return save(target, records.put(target, "skill-usage", value), dry_run, usage=value)


def herdr_readiness(root, runtime, discovery):
    """Assess independently supplied discovery and current bundled guidance."""
    from pathlib import Path

    from logbook_cli.adapters import herdr

    result = {
        "skill": {"status": "unknown"},
        "integration": {"status": "unknown"},
        "session": {"status": "unknown"},
        "server": {"status": "unknown"},
    }
    try:
        bundled = herdr.invoke("local", "--skill", raw=True)
    except LbError:
        result["skill"]["reason"] = "bundled guidance unavailable"
        return result
    if discovery.get("verified") is not True:
        result["skill"]["reason"] = "runtime discovery unverified"
    elif "herdr" not in discovery.get("names", []):
        result["skill"]["status"] = "undiscoverable"
    else:
        statuses = []
        for entry in discovery.get("paths", []):
            path = Path(entry)
            try:
                if not path.exists():
                    statuses.append("missing")
                elif not path.is_file():
                    statuses.append("unreadable")
                else:
                    text = path.read_text()
                    statuses.append("current" if text == bundled else "stale")
            except (OSError, UnicodeError):
                statuses.append("unreadable")
        result["skill"]["status"] = statuses[0] if len(statuses) == 1 else "unknown"
    try:
        raw = herdr.invoke("local", "integration", "status", raw=True)
        try:
            result["integration"]["status"] = (
                json.loads(raw).get("result", {}).get(runtime, "unknown")
            )
        except ValueError:
            match = re.search(
                r"(?m)^" + re.escape(runtime) + r": (current|outdated|not installed)\b",
                raw,
            )
            if match:
                result["integration"]["status"] = {
                    "current": "ready",
                    "outdated": "outdated",
                    "not installed": "missing",
                }[match[1]]
        status = herdr.invoke("local", "status", "--json")
        server = status.get("server", {})
        result["server"]["status"] = (
            "ready"
            if server.get("running") and server.get("compatible") is True
            else "unknown"
        )
    except LbError:
        pass
    return result
