"""Markdown parsing, path validation, and logbook rules."""

from __future__ import annotations

import json
import os
import re
import shlex
import stat
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlparse

from logbook_cli.format import (
    LABELS,
    MARKER_RE,
    PREFLIGHT_MARKER,
    STAGE_MARKERS,
    STATUS_RE,
    SUMMARY_TEXT,
    TAIL_SEPARATOR,
    field_value,
    language,
    machine_group,
    marker_style,
    prefix,
    skill_chain,
    split_marker,
    task_metadata,
)
from logbook_cli.link_records import (
    LINK_CONTENT_SKIPPED,
    LinkInspection,
    comment_open,
    inspect_links,
)
from logbook_cli.models import (
    Field,
    Stage,
    StageStatus,
    Task,
    TaskAnnotation,
    derive_stage_status,
)

EXIT_ISSUES, EXIT_USAGE, EXIT_PATH, EXIT_REFUSED = 1, 2, 3, 4
TASK_RE = re.compile(
    r"^(?P<indent>[ \t]*)[-*+] \[(?P<state>[^\]\r\n]+)\] (?P<text>.*?)(?:\r?\n)?$"
)
H2_RE = re.compile(r"^##\s+(?P<title>.*?)(?:\r?\n)?$")
H1_RE = re.compile(r"^#(?!#)\s+")
FENCE_RE = re.compile(r"^[ \t]*([`~])\1{2,}")
EMOJI_RE = MARKER_RE
STAGE_RE = re.compile(r"^Stage\s+\d+[a-z]?\b", re.IGNORECASE)
PLACEHOLDER_RE = re.compile(r"^(?:Stage placeholder[:：]|阶段占位[:：])(.*)")
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


class LbError(Exception):
    def __init__(self, message: str, code: int = EXIT_PATH) -> None:
        super().__init__(message)
        self.message, self.code = message, code


@dataclass
class Document:
    path: Path
    root: Path
    data: bytes
    text: str
    lines: list[str]
    offsets: list[int]
    stages: list[Stage]
    headings: list[tuple[int, str]]
    comment_tail_lines: list[int]
    preflight: list[dict]
    status_lines: list[dict]

    state_data: bytes | None = None
    metadata: dict = field(default_factory=dict)
    dependencies: list[tuple[Path, bytes | None]] = field(default_factory=list)
    state_dependencies: list[tuple[Path, bytes | None]] = field(default_factory=list)

    markdown_authority: bool = False
    sync_status: str = "missing"
    migration_plan: str | None = None
    legacy_history: dict = field(default_factory=dict)
    legacy_metadata: dict = field(default_factory=dict)
    run_events: list[dict] = field(default_factory=list)
    run_event_context: bytes | None = None
    unified_state_path: Path | None = None
    task_dependency_graph: dict[str, list[str]] | None = None

    @property
    def state_path(self) -> Path:
        from logbook_cli.state import path_for

        return self.unified_state_path or path_for(self.path, self.root)

    @property
    def locale(self) -> str:
        return language(
            "".join(line for _, line in visible_lines(self.lines) if line is not None)
        )

    @property
    def token(self) -> str:
        from logbook_cli.state import token

        state_data = self.run_event_context if self.markdown_authority else self.state_data
        return token(self.data, state_data)


def root_path(value: str) -> Path:
    try:
        return Path(value).resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise LbError(f"--root {value!r}: path cannot be resolved: {exc}") from exc


def path_error(
    field: str, value: str, root: Path, reason: str, *, code: int = EXIT_PATH
) -> LbError:
    return LbError(f"{field} {value!r} (root {root}): {reason}", code)


def safe_path(root: Path, value: str, *, field: str = "path") -> Path:
    raw = Path(value)
    candidate = raw if raw.is_absolute() else root / raw
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError as exc:
        raise path_error(field, value, root, "path does not exist") from exc
    except (OSError, RuntimeError, ValueError) as exc:
        raise path_error(field, value, root, f"path cannot be resolved: {exc}") from exc
    if not resolved.is_relative_to(root):
        raise path_error(field, value, root, "path escapes the root")
    try:
        regular = resolved.is_file()
    except OSError as exc:
        raise path_error(field, value, root, f"cannot check file type: {exc}") from exc
    if not regular:
        raise path_error(field, value, root, "not a file")
    return resolved


def visible_lines(lines: list[str]):
    """Yield (line, visible prefix) outside fences/comments.

    An inline comment hides only its own suffix; parsing still retains the
    original physical line for task identity. Structure after a multi-line
    comment closes is deliberately rejected as ambiguous.
    """
    fence: tuple[str, int] | None = None
    comment = False
    for index, line in enumerate(lines):
        if fence:
            char, width = fence
            if re.match(
                rf"^[ \t]*{re.escape(char)}{{{width},}}[ \t]*(?:\r?\n)?$", line
            ):
                fence = None
            continue
        if comment:
            if "-->" in line:
                tail = line.split("-->", 1)[1]
                comment = comment_open(tail)
                if tail.strip():
                    yield index, None
            continue
        # A fence's info string can contain literal HTML comment markers.
        marker = FENCE_RE.match(line)
        if marker:
            fence = (marker.group(1), len(marker.group(0).lstrip()))
            continue
        if "<!--" in line:
            visible = line.split("<!--", 1)[0]
            comment = comment_open(line)
            if visible.strip():
                yield index, visible
            continue
        yield index, line


def parse(path: Path, root: Path) -> Document:
    import fcntl

    from logbook_cli import unified
    from logbook_cli.state import load

    _, new_state = unified.locate(root, path)
    if new_state:
        from logbook_cli.repository import read_document

        return read_document(root, path)

    directory = os.open(root, os.O_RDONLY)
    try:
        try:
            fcntl.flock(directory, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise LbError("another document writer is active", EXIT_REFUSED) from exc
        state_data, metadata = load(path, root)
        doc = parse_text(path.read_bytes(), path, root)
        doc.state_data, doc.metadata = state_data, metadata
        from logbook_cli.task_records import hydrate

        hydrate(doc)
        return doc
    finally:
        os.close(directory)


def parse_text(
    data: bytes, path: Path, root: Path, source: Document | None = None
) -> Document:
    """Parse an in-memory candidate with the same rules as a file on disk."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise LbError(f"not UTF-8 Markdown: {path}") from exc
    lines = text.splitlines(keepends=True)
    offsets, pos = [], 0
    for line in lines:
        offsets.append(pos)
        pos += len(line)
    stages: list[Stage] = []
    headings: list[tuple[int, str]] = []
    current: Stage | None = None
    comment_tail_lines = []
    preflight = []
    status_lines = []
    for index, visible in visible_lines(lines):
        if visible is None:
            comment_tail_lines.append(index + 1)
            continue
        line = lines[index]
        if current is None and STATUS_RE.match(visible):
            status_lines.append(
                {
                    "line": index + 1,
                    "start": offsets[index],
                    "end": offsets[index] + len(line),
                    "raw": line.rstrip("\r\n"),
                }
            )
        h2 = H2_RE.match(visible)
        if h2:
            display = h2.group("title")
            title, emoji, style = split_marker(display)
            current = Stage(
                title,
                display,
                index + 1,
                offsets[index],
                offsets[index] + len(line),
                emoji,
                bool(STAGE_RE.match(title)),
                [],
                [],
            )
            stages.append(current)
            current.marker_style = style
            headings.append((index + 1, title))
            continue
        placeholder = PLACEHOLDER_RE.match(visible)
        if current and placeholder:
            current.placeholder_declarations.append((index + 1, placeholder[1].strip()))
        task = TASK_RE.match(line) if TASK_RE.match(visible) else None
        if task and PREFLIGHT_MARKER in task.group("text"):
            preflight.append(
                {
                    "line": index + 1,
                    "text": task.group("text"),
                    "indent": task.group("indent"),
                    "stage": current.title if current else None,
                }
            )
        if task and current and task.group("indent") == "":
            if task.group("state").lower() not in {" ", "/", "x", "-", "!"}:
                current.unknown_task_lines.append(index + 1)
            state_at = offsets[index] + line.index("[") + 1
            current.tasks.append(
                Task(
                    current.title,
                    task.group("state").lower(),
                    task.group("text"),
                    index + 1,
                    offsets[index],
                    state_at,
                    offsets[index] + len(line),
                    task.group("indent"),
                )
            )
        elif current and re.match(r"^[-*+] \[[^]]+\] ", visible):
            current.unknown_task_lines.append(index + 1)
    visibility = dict(visible_lines(lines))
    for stage in stages:
        for item in stage.tasks:
            task_metadata(item)
            records = []
            for index in range(item.line, len(lines)):
                line = lines[index]
                if line.strip() and not line.startswith((" ", "\t")):
                    break
                visible = visibility.get(index)
                if visible:
                    child = re.match(r"^ {4}[-*+] (.*)", visible)
                    value = field_value(child[1]) if child else None
                    if value:
                        kind, body, label = value
                        item.annotations.append(
                            TaskAnnotation(kind, body, index + 1, label)
                        )
                        if kind is Field.RESOLUTION:
                            records.append(body)
            if not records:
                continue
            try:
                from logbook_cli.state import unique_object
                from logbook_cli.task_records import valid_resolution

                record = json.loads(records[0], object_pairs_hook=unique_object)
                valid = len(records) == 1 and valid_resolution(record, item)
            except (ValueError, TypeError):
                valid = False
            if valid:
                item.resolution = record
            else:
                item.resolution_error = True
    doc = Document(
        path,
        root,
        data,
        text,
        lines,
        offsets,
        stages,
        headings,
        comment_tail_lines,
        preflight,
        status_lines,
        source.state_data if source else None,
        source.metadata if source else {},
    )
    if source is not None and source.markdown_authority:
        from logbook_cli.repository import markdown_document

        candidate = markdown_document(
            data, path, root,
            resolution_records=(source.legacy_history, source.legacy_metadata),
        )
        candidate.legacy_history = source.legacy_history
        candidate.legacy_metadata = source.legacy_metadata
        candidate.unified_state_path = source.unified_state_path
        return candidate
    if source is not None:
        from logbook_cli.task_records import hydrate

        hydrate(doc)
    return doc


def stage_state(stage: Stage) -> str | None:
    """Compatibility renderer for the public Markdown/JSON marker."""
    status = derive_stage_status(stage)
    return STAGE_MARKERS[stage.marker_style][status] if status else None


def next_task(doc: Document) -> Task | None:
    from logbook_cli.lifecycle import get

    if get(doc)["value"] in {"paused", "completed", "terminated"}:
        return None
    return next(
        (
            task
            for stage in doc.stages
            if stage.is_delivery
            for task in stage.tasks
            if task.effective_state in ("pending", "active")
        ),
        None,
    )


def summary_derived(
    doc: Document, locale: str | None = None, style: str | None = None
) -> str:
    locale = locale or doc.locale
    words = SUMMARY_TEXT[locale]
    in_flight = next(
        (
            s
            for s in doc.stages
            if s.is_delivery and derive_stage_status(s) is not StageStatus.SETTLED
        ),
        None,
    )
    if in_flight is None:
        status = StageStatus.SETTLED
        text = (
            words["settled"]
            if any(t.resolution for s in doc.stages if s.is_delivery for t in s.tasks)
            else words["complete"]
        )
    else:
        status = derive_stage_status(in_flight) or StageStatus.IN_PROGRESS
        text = in_flight.title
    style = style or (
        in_flight.marker_style
        if in_flight
        else next((s.marker_style for s in doc.stages if s.is_delivery), "emoji")
    )
    parts = [prefix(Field.STATUS, locale) + STAGE_MARKERS[style][status] + " " + text]
    if doc.preflight:
        parts.append(
            PREFLIGHT_MARKER + " " + words["pending"].format(count=len(doc.preflight))
        )
    incomplete = next_task(doc)
    if incomplete is not None:
        parts.append(words["next"] + incomplete.text)
    return " · ".join(parts)


def summary_lines(doc: Document) -> list[dict]:
    records = []
    for record in doc.status_lines:
        raw = record["raw"]
        match = STATUS_RE.match(raw)
        assert match is not None
        locale = "zh" if match[1] == LABELS["zh"][Field.STATUS] else "en"
        body = raw[match.end() :]
        head, separator, tail = body.partition(TAIL_SEPARATOR[locale])
        marker = MARKER_RE.match(head)
        owned = (
            bool(
                marker
                and any(
                    marker[1] in values.values() for values in STAGE_MARKERS.values()
                )
            )
            and "<!--" not in raw
        )
        item = {**record, "owned": owned, "current": raw}
        if owned and marker is not None:
            derived = summary_derived(doc, locale, marker_style(marker[1]))
            # Keep the original field spelling and colon spacing.
            derived_body = derived[len(prefix(Field.STATUS, locale)) :]
            item["target"] = (
                raw[: match.end()]
                + derived_body
                + (" " + separator + tail if separator else "")
            ).rstrip()
        records.append(item)
    return records


def workdirs(doc: Document) -> list[dict]:
    result, group = [], None
    for index, line in directory_items(doc):
        top = machine_group(line)
        child = re.match(r"^  - `([^`]+)`\s*$", line)
        if top:
            group = {**top, "paths": [], "line": index + 1}
            result.append(group)
        elif child and group:
            group["paths"].append({"path": child.group(1), "line": index + 1})
        elif line.startswith("- "):
            group = None
    return result


def directory_items(doc: Document):
    """Return only the contiguous list immediately following 工作目录：."""
    visible = [
        (index, line) for index, line in visible_lines(doc.lines) if line is not None
    ]
    for position, (index, _) in enumerate(visible):
        if (
            not (value := field_value(doc.lines[index]))
            or value[0] is not Field.DIRECTORIES
        ):
            continue
        started = False
        for next_index, raw_line in visible[position + 1 :]:
            line = raw_line.rstrip("\r\n")
            if re.match(r"^#{1,2}\s", line):
                return
            if not line.strip() and not started:
                continue
            if re.match(r"^(?:- |  - )", line):
                started = True
                yield next_index, line
                continue
            return
        return


def links_for(doc: Document, stage: Stage | None = None) -> list[dict]:
    start_line, end_line = 0, len(doc.lines)
    if stage:
        start_line = stage.line
        later = [s.line - 1 for s in doc.stages if s.line > stage.line]
        end_line = min(later) if later else len(doc.lines)
    links = []
    for i, line in visible_lines(doc.lines):
        if line is None:
            continue
        if not start_line <= i < end_line:
            continue
        for label, target in LINK_RE.findall(line):
            links.append({"label": label, "target": target, "line": i + 1})
    return links


def context(doc: Document, *, no_link_content: bool = False) -> dict:
    from logbook_cli.link_records import observations
    from logbook_cli.task_identity import bindings, snapshot

    verification_records, verification_errors = observations(
        doc, links_for(doc), no_link_content=no_link_content
    )
    identity_errors = []
    try:
        managed = {
            task.line: snapshot(task, item, doc, read_only=True) for task, _, item in bindings(doc).values()
        }
    except LbError as exc:
        managed = {}
        identity_errors.append(exc.message)
    incomplete = next_task(doc)
    records = [
        link
        for link in links_for(doc)
        if "/thinking/" in link["target"] or "/prompts/" in link["target"]
    ]
    return {
        "sync_status": doc.sync_status,
        "path": str(doc.path.relative_to(doc.root)),
        "version_token": doc.token,
        "state_path": str(doc.state_path.relative_to(doc.root)),
        "metadata": doc.metadata,
        **({"legacy_history": doc.legacy_history} if doc.legacy_history else {}),
        **({"legacy_metadata": doc.legacy_metadata} if doc.legacy_metadata else {}),
        "task_identity_errors": identity_errors,
        "stages": [
            {
                "title": s.title,
                "line": s.line,
                "emoji": s.emoji,
                "derived_emoji": stage_state(s),
                "delivery_stage": s.is_delivery,
                "placeholder_reason": s.placeholder_reason,
                "tasks": [
                    {
                        "text": task.text,
                        "id": managed.get(task.line, {}).get("id"),
                        "lifecycle": managed.get(task.line),
                        "state": task.state,
                        "line": task.line,
                        "repositories": task.repositories,
                        "human": task.human,
                        "resolution": task.resolution,
                        "preflight": task.preflight_blocker,
                        "annotations": [
                            {
                                "kind": a.kind.value,
                                "value": a.value,
                                "line": a.line,
                                **(
                                    {
                                        "names": list(skill_chain(a.value).names),
                                        "diagnostics": list(
                                            skill_chain(a.value).diagnostics
                                        ),
                                    }
                                    if a.kind is Field.SKILLS
                                    else {}
                                ),
                            }
                            for a in task.annotations
                        ],
                    }
                    for task in s.tasks
                ],
            }
            for s in doc.stages
        ],
        "next_task": None
        if incomplete is None
        else {
            "stage": incomplete.stage,
            "state": incomplete.state,
            "text": incomplete.text,
            "line": incomplete.line,
            "repositories": incomplete.repositories,
            "human": incomplete.human,
            "preflight": incomplete.preflight_blocker,
        },
        "work_directories": workdirs(doc),
        "related_links": links_for(doc),
        "link_verifications": verification_records,
        "link_verification_errors": verification_errors,
        "bound_records": records,
        "preflight_blockers": doc.preflight,
        "preflight_clear": not doc.preflight,
        "notes": "bound_records contains only explicitly linked prompts/thinking paths; file names are not inferred.",
        "preflight_rule": f"a {PREFLIGHT_MARKER} preflight discussion item halts the whole logbook; all CLI writes are refused until a human resolves it in the logbook",
    }


def h1_count(doc: Document) -> int:
    return sum(
        1
        for _, line in visible_lines(doc.lines)
        if line is not None and H1_RE.match(line)
    )


def is_logbook(doc: Document) -> bool:
    return (
        h1_count(doc) == 1
        and bool(doc.stages)
        and any(s.is_delivery or s.tasks for s in doc.stages)
    )


def discover(
    root: Path, project_root: str = "projects", *, markdown_only: bool = False
) -> list[Path]:
    relative = Path(project_root)
    if relative.is_absolute() or not project_root or ".." in relative.parts:
        raise LbError(f"invalid project root: {project_root}")
    projects = contained_directory(root, root / relative)
    if projects is None:
        return []
    answer: list[Path] = []
    try:
        candidates = sorted(projects.iterdir())
    except OSError as exc:
        raise LbError(f"cannot inspect projects: {exc}") from exc
    for project in candidates:
        try:
            project_resolved = contained_directory(root, project)
            if project_resolved is None:
                continue
            docs = contained_directory(root, project_resolved / "docs")
            if docs is None:
                continue
            for path in sorted(docs.iterdir()):
                try:
                    if path.suffix != ".md":
                        continue
                    resolved = safe_path(root, str(path))
                    if markdown_only:
                        from logbook_cli.state import read_regular

                        doc = parse_text(read_regular(root, resolved), resolved, root)
                    else:
                        doc = parse(resolved, root)
                    if is_logbook(doc):
                        answer.append(resolved)
                except RuntimeError as exc:
                    raise LbError(
                        f"cannot resolve discovery path {path}: {exc}"
                    ) from exc
                except (OSError, ValueError, LbError):
                    continue
        except RuntimeError as exc:
            raise LbError(f"cannot resolve discovery path {project}: {exc}") from exc
        except (OSError, ValueError, LbError):
            # An external or looping project link is never traversed.
            continue
    return answer


def contained_directory(root: Path, candidate: Path) -> Path | None:
    """Resolve a directory before inspecting it; never traverse an escape."""
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError:
        return None
    except (OSError, RuntimeError) as exc:
        raise LbError(f"cannot resolve directory {candidate}: {exc}") from exc
    try:
        resolved.relative_to(root)
    except ValueError:
        return None
    if not resolved.is_dir():
        return None
    return resolved


def resolve_link_target(
    root: Path, document: Path, target: str
) -> tuple[str, Path | None]:
    """Inspect only local path components inside root, including symlink hops."""
    try:
        parsed = urlparse(target)
        if parsed.scheme not in {"", "file"}:
            return "external", None
        if parsed.netloc:
            return "outside", None
        if parsed.scheme == "file" and not parsed.path:
            return "unreadable", None
        raw = Path(unquote(parsed.path)).expanduser()
    except (ValueError, RuntimeError):
        return "unreadable", None
    candidate = document.parent / raw if not raw.is_absolute() else raw
    if not parsed.path:
        candidate = document

    remaining = candidate
    hops = 0
    while True:
        if not remaining.is_relative_to(root) or not Path(
            os.path.normpath(remaining)
        ).is_relative_to(root):
            return "outside", None
        parts = remaining.relative_to(root).parts
        current = root
        for index, part in enumerate(parts):
            if part == "..":
                if current == root:
                    return "outside", None
                current = current.parent
                continue
            current /= part
            try:
                if stat.S_ISLNK(current.lstat().st_mode):
                    remaining = (
                        current.parent / current.readlink() / Path(*parts[index + 1 :])
                    )
                    hops += 1
                    if hops > 40:
                        return "unreadable", None
                    break
            except (FileNotFoundError, NotADirectoryError):
                return "missing", None
            except (OSError, ValueError):
                return "unreadable", None
        else:
            return "ok", current


def check(doc: Document, *, no_link_content: bool = False) -> list[dict]:
    return check_diagnostics(doc, inspect_links(doc, no_link_content=no_link_content))


def check_diagnostics(doc: Document, inspection: LinkInspection) -> list[dict]:
    issues = []
    h1 = h1_count(doc)
    if h1 != 1:
        issues.append(issue(doc, 1, "H1_COUNT", "logbook needs exactly one H1"))
    if not is_logbook(doc):
        issues.append(
            issue(
                doc, 1, "NOT_LOGBOOK", "does not match the conservative logbook shape"
            )
        )
    for stage in doc.stages:
        if stage.placeholder_reason:
            issues.append(
                issue(
                    doc,
                    stage.placeholder_declarations[0][0],
                    "STAGE_PLACEHOLDER",
                    stage.placeholder_reason,
                )
            )
        elif stage.placeholder_declarations:
            issues.append(
                issue(
                    doc,
                    stage.placeholder_declarations[0][0],
                    "INVALID_STAGE_PLACEHOLDER",
                    "declare one nonempty placeholder reason in a delivery stage with no tasks",
                )
            )
        if stage.is_delivery and not stage.tasks and not stage.placeholder_reason:
            issues.append(
                issue(
                    doc,
                    stage.line,
                    "EMPTY_STAGE",
                    "delivery stage has no tasks; emoji is not derived",
                )
            )
        expected = stage_state(stage)
        if stage.is_delivery and expected and stage.emoji != expected:
            issues.append(
                issue(
                    doc,
                    stage.line,
                    "STAGE_EMOJI",
                    f"expected {expected}, found {stage.emoji or 'none'}",
                )
            )
        if any(t.state == "-" and t.resolution is None for t in stage.tasks):
            issues.append(
                issue(
                    doc,
                    stage.line,
                    "SKIPPED_EXPLICIT",
                    "[-] is an explicit skipped/not-applicable record and is not auto-approved",
                )
            )
        for task in stage.tasks:
            if task.resolution_error:
                issues.append(
                    issue(
                        doc,
                        task.line,
                        "INVALID_RESOLUTION",
                        "Resolution basis is missing, stale or conflicting. Restore the verified original text or preserve the old line as Historical disposition and resolve again.",
                    )
                )
        for line in stage.unknown_task_lines:
            issues.append(
                issue(
                    doc,
                    line,
                    "UNKNOWN_TASK_STATE",
                    "unknown top-level checkbox state is not a schedulable task",
                )
            )
    for line in doc.comment_tail_lines:
        issues.append(
            issue(
                doc,
                line,
                "COMMENT_STRUCTURE_AMBIGUOUS",
                "structure after a closing HTML comment is not parsed",
            )
        )
    for stage in doc.stages:
        seen: dict[str, list[int]] = {}
        for task in stage.tasks:
            seen.setdefault(task.text, []).append(task.line)
        for text, lines in seen.items():
            if len(lines) > 1 and any(
                task.state != "x" for task in stage.tasks if task.text == text
            ):
                issues.append(
                    issue(
                        doc,
                        lines[1],
                        "DUPLICATE_TASK_TEXT",
                        f"duplicate task text {text!r} appears {len(lines)}x (lines {lines}); CLI writes by stage+task text and will refuse these as ambiguous",
                    )
                )
    for blocker in doc.preflight:
        issues.append(
            issue(
                doc,
                blocker["line"],
                "PREFLIGHT_BLOCKER",
                f"{PREFLIGHT_MARKER} preflight discussion item halts the whole logbook; resolve by human decision before advancing",
            )
        )
    from logbook_cli.task_identity import acceptance_issues

    try:
        issues.extend(
            issue(doc, 1, "TASK_STATE_INVALID", message)
            for message in acceptance_issues(doc)
        )
    except LbError as exc:
        issues.append(issue(doc, 1, "TASK_STATE_INVALID", exc.message))
    skipped_links = {
        (row["line"], row["label"], row["target"])
        for row in inspection.records
        if row["invalidation_reason"] == LINK_CONTENT_SKIPPED
    }
    state_path = str(doc.state_path.relative_to(doc.root))
    issues.extend(
        {
            **issue(doc, 1, "LINK_VERIFICATION_INVALID", error["reason"]),
            "path": state_path,
        }
        for error in inspection.errors
    )
    for link in inspection.links:
        existence = link["existence"]
        if existence == "unobserved" and link["outcome"] != "verified":
            issues.append(
                issue(
                    doc,
                    link["line"],
                    "LINK_UNVERIFIED",
                    f"external link has no applicable verified observation: {link['target']}",
                )
            )
        elif (link["line"], link["label"], link["target"]) in skipped_links:
            issues.append(
                issue(
                    doc,
                    link["line"],
                    "LOCAL_LINK_CONTENT_UNCHECKED",
                    f"{LINK_CONTENT_SKIPPED}: {link['target']}",
                )
            )
        elif existence in {"outside-root", "unreadable"}:
            reason = (
                "outside root" if existence == "outside-root" else "could not be inspected"
            )
            issues.append(
                issue(
                    doc,
                    link["line"],
                    "LOCAL_LINK_UNVERIFIED",
                    f"local link {reason}: {link['target']}",
                )
            )
        elif existence == "missing":
            issues.append(
                issue(
                    doc,
                    link["line"],
                    "LOCAL_LINK_MISSING",
                    f"local link missing: {link['target']}",
                )
            )
    dirs = workdirs(doc)
    for group in dirs:
        if not group["paths"]:
            issues.append(
                issue(
                    doc,
                    group["line"],
                    "DIRECTORY_EMPTY_GROUP",
                    "directory group has no paths",
                )
            )
    issues.extend(directory_issues(doc))
    return issues


def structure_summary(diagnostics: list[dict]) -> dict:
    issues = [
        row
        for row in diagnostics
        if row["category"] == "structural_error"
        and row["code"] != "LINK_VERIFICATION_INVALID"
    ]
    return {"status": "failed" if issues else "passed", "diagnostics": issues}


def directory_issues(doc: Document) -> list[dict]:
    issues, group_seen = [], False
    for index, line in directory_items(doc):
        if machine_group(line):
            group_seen = True
            continue
        child = re.match(r"^  - `([^`]+)`\s*$", line)
        if child:
            value = child.group(1)
            if not group_seen:
                issues.append(
                    issue(
                        doc,
                        index + 1,
                        "DIRECTORY_GROUP",
                        "directory path appears before a machine group",
                    )
                )
            if not value.startswith(("/", "~/")) or value.endswith("/"):
                issues.append(
                    issue(
                        doc,
                        index + 1,
                        "DIRECTORY_PATH",
                        "directory must be absolute or ~/ path without trailing /",
                    )
                )
        else:
            if line.startswith("- "):
                group_seen = False
            issues.append(
                issue(
                    doc,
                    index + 1,
                    "DIRECTORY_FORMAT",
                    "expected named or legacy machine group or two-space indented backticked path",
                )
            )
    return issues


def issue(doc: Document, line: int, code: str, message: str) -> dict:
    category, severity = {
        "STAGE_PLACEHOLDER": ("stage_placeholder", "notice"),
        "LINK_UNVERIFIED": ("verification_limit", "notice"),
        "LOCAL_LINK_UNVERIFIED": ("verification_limit", "notice"),
        "LOCAL_LINK_CONTENT_UNCHECKED": ("verification_limit", "notice"),
        "LOCAL_LINK_MISSING": ("broken_link", "error"),
        "STAGE_EMOJI": ("status", "error"),
        "SKIPPED_EXPLICIT": ("status", "error"),
        "PREFLIGHT_BLOCKER": ("status", "error"),
    }.get(code, ("structural_error", "error"))
    return {
        "path": str(doc.path.relative_to(doc.root)),
        "line": line,
        "code": code,
        "message": message,
        "category": category,
        "severity": severity,
    }


def find_task(doc: Document, stage_name: str, task_text: str) -> Task:
    matches = [
        t
        for s in doc.stages
        if s.title == stage_name
        for t in s.tasks
        if t.text == task_text
    ]
    if len(matches) != 1:
        reason = "no task matched" if not matches else "task match is ambiguous"
        raise LbError(f"{reason}; use exact --stage and --task text", EXIT_REFUSED)
    return matches[0]


def context_command(doc: Document, *, execution: bool = False) -> str:
    route = ["log", "execution", "context"] if execution else ["log", "context"]
    return shlex.join(
        [
            "lb",
            "--root",
            str(doc.root),
            *route,
            str(doc.path.relative_to(doc.root)),
            "--json",
        ]
    )


def require_token(doc: Document, token: str | None) -> None:
    if not doc.markdown_authority:
        require_version_token(doc, token)


def require_version_token(doc: Document, token: str | None) -> None:
    if not token:
        raise LbError(
            f"write commands require --expect-version for {doc.path.relative_to(doc.root)}; "
            f"read `{context_command(doc)}` and extract version_token",
            EXIT_REFUSED,
        )
    if token != doc.token:
        raise LbError(
            f"version token differs for {doc.path.relative_to(doc.root)}; "
            f"reread `{context_command(doc)}` and review changes before retrying. "
            "Extract version_token programmatically; tokens from other files are not interchangeable.",
            EXIT_REFUSED,
        )


def require_preflight_clear(doc: Document) -> None:
    # A 🔮 preflight discussion item halts the whole logbook.  The gate is
    # lifted only by a human editing the logbook text, never by the CLI.
    if doc.preflight:
        where = ", ".join(f"line {b['line']}" for b in doc.preflight)
        raise LbError(
            f"logbook blocked by {PREFLIGHT_MARKER} preflight discussion item(s) at {where}; "
            "resolve by human decision in the logbook before writing",
            EXIT_REFUSED,
        )
