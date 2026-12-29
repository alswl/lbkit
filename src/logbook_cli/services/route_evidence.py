"""Read and update the bounded readiness evidence section in Thinking."""

import json
import re

from logbook_cli import state, task_identity, unified
from logbook_cli.document import (
    EXIT_REFUSED,
    LbError,
    path_error,
    safe_path,
    visible_lines,
)
from logbook_cli.state import unique_object

HEADING = "## 路线确认与预检"
HEADINGS = re.compile(r"^## 路线确认与预检[ \t]*\r?$")
NEXT_HEADING = re.compile(r"^ {0,3}#{1,2}(?=[ \t\r\n]|$)")
FENCE_LINE = re.compile(r"(?m)^[ \t]*(?:`{3,}|~{3,})[^\r\n]*")
JSON_BLOCK = re.compile(
    r"(?ms)^[ \t]*```json\r?\n(.*?)\r?\n^```[ \t]*(?:\r?\n|$)"
)
FIELDS = {"run_ref", "confirmations", "observations", "grants"}
CRITERIA_DIGEST = re.compile(r"[0-9a-f]{64}")
OBSERVATION_SCOPE = ("scope", "task_id", "object", "action")
LEGACY_OBSERVATION_SCOPE = (
    *OBSERVATION_SCOPE, "route_ref", "machine", "actor", "candidate_ref",
    "check_id", "subject_id",
)


def _validate_observation(row):
    if "action" not in row:
        return
    task_id = row.get("task_id")
    if (
        row["action"] not in ("dispatch", "takeover")
        or not isinstance(task_id, str)
        or not task_id.strip()
        or row.get("scope") == "route"
    ):
        raise LbError(
            "observation action must be dispatch or takeover on a task observation",
            EXIT_REFUSED,
        )


def _section(text, path=None):
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    headings = [
        (index, line)
        for index, line in visible_lines(lines)
        if line is not None and NEXT_HEADING.match(line)
    ]
    matches = [
        i
        for i, (_, line) in enumerate(headings)
        if HEADINGS.fullmatch(line.rstrip("\n"))
    ]
    if len(matches) > 1:
        line = headings[matches[1]][0] + 1
        raise _evidence_error(path, line, "duplicate route readiness evidence sections")
    if not matches:
        return None
    i = matches[0]
    start = offsets[headings[i][0]]
    end = offsets[headings[i + 1][0]] if i + 1 < len(headings) else len(text)
    return start, end


def _validate(value):
    if not isinstance(value, dict) or set(value) != FIELDS:
        raise LbError("invalid route readiness evidence fields", EXIT_REFUSED)
    if not isinstance(value["run_ref"], str) or not value["run_ref"].strip():
        raise LbError("route evidence requires a run reference", EXIT_REFUSED)
    if any(not isinstance(value[key], list) for key in FIELDS - {"run_ref"}):
        raise LbError("route evidence records must be lists", EXIT_REFUSED)
    if any(
        not isinstance(item, dict)
        for key in FIELDS - {"run_ref"}
        for item in value[key]
    ):
        raise LbError("route evidence records must be objects", EXIT_REFUSED)
    for observation in value["observations"]:
        _validate_observation(observation)


def _evidence_error(path, line, message):
    location = f"{path}:{line}" if path is not None else f"line {line}"
    return LbError(f"{location}: {message}", EXIT_REFUSED)


def _reject_json_constant(constant):
    raise ValueError(f"invalid JSON constant: {constant}")


def parse_evidence(text, *, path=None, on_format_error=None):
    """Read one section, optionally reporting surrounding content for inspection."""
    section = _section(text, path)
    if section is None:
        return None
    start, end = section
    heading_line = text.count("\n", 0, start) + 1
    body = text[start:end].partition("\n")[2]
    fences = list(FENCE_LINE.finditer(body))
    match = JSON_BLOCK.search(body)
    if len(fences) != 2 or match is None:
        raise _evidence_error(path, heading_line, "expected one fenced route evidence JSON block")
    json_line = heading_line + 1 + body.count("\n", 0, match.start(1))
    try:
        value = json.loads(
            match.group(1), object_pairs_hook=unique_object, parse_constant=_reject_json_constant
        )
    except (ValueError, RecursionError) as exc:
        line = json_line + (exc.lineno - 1 if isinstance(exc, json.JSONDecodeError) else 0)
        raise _evidence_error(path, line, "invalid route readiness evidence JSON") from exc
    try:
        _validate(value)
    except LbError as exc:
        raise _evidence_error(path, json_line, str(exc)) from exc
    for offset, outside in ((0, body[:match.start()]), (match.end(), body[match.end():])):
        if outside.strip():
            first = len(outside) - len(outside.lstrip())
            line = heading_line + 1 + body.count("\n", 0, offset + first)
            error = _evidence_error(path, line, "unexpected content outside route evidence JSON block")
            if on_format_error is None:
                raise error
            on_format_error(error)
    return value


def replace_evidence(text, value):
    _validate(value)
    section = _section(text)
    if section is not None and parse_evidence(text) == value:
        return text
    newline = "\r\n" if "\r\n" in text else "\n"
    try:
        serialized = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    except ValueError as exc:
        raise LbError("invalid route readiness evidence JSON", EXIT_REFUSED) from exc
    serialized = serialized.replace("\n", newline)
    replacement = f"{HEADING}{newline}{newline}```json{newline}{serialized}{newline}```{newline}{newline}"
    if section is None:
        prefix = text
        if prefix and not prefix.endswith(("\n", "\r")):
            prefix += newline
        if prefix and not prefix.endswith(newline * 2):
            prefix += newline
        return prefix + replacement
    return text[: section[0]] + replacement + text[section[1] :]


def _with_observation_id(run_id, row):
    if "id" in row:
        return row
    return {**row, "id": "obs-" + unified.digest([run_id, row])}


def _observation_history(history, proposed, run_id):
    """Match the immutable prefix, including replays of deduplicated appends."""
    matched = 0
    seen = {}
    for offset, row in enumerate(proposed):
        if matched == len(history):
            return matched, offset
        saved = history[matched]
        candidate = _with_observation_id(run_id, row) if "id" in saved else row
        encoded = unified.encode(candidate)
        identity = candidate.get("id")
        if encoded == unified.encode(saved):
            matched += 1
            if isinstance(identity, str):
                seen[identity] = encoded
        elif not isinstance(identity, str) or seen.get(identity) != encoded:
            return matched, offset
    return matched, len(proposed)


def merge_evidence(previous, proposed, run_id):
    """Accept a replacement only if it retains the run and its recorded history."""
    _validate(proposed)
    if proposed["run_ref"] != run_id or (
        previous is not None and previous["run_ref"] != run_id
    ):
        raise LbError("route evidence belongs to a different run", EXIT_REFUSED)
    merged = {"run_ref": run_id}
    for key in ("confirmations", "observations", "grants"):
        # Preserve previously saved history, including sources older writers accepted.
        history = previous[key] if previous is not None else []
        offset = len(history)
        if key == "observations":
            matched, offset = _observation_history(history, proposed[key], run_id)
            preserved = matched == len(history)
        else:
            preserved = unified.encode(proposed[key][:offset]) == unified.encode(history)
        if not preserved:
            raise LbError(
                "route evidence history changed; reread before updating", EXIT_REFUSED
            )
        rows = list(history)
        by_id = {row["id"]: row for row in history if isinstance(row.get("id"), str)}
        for index, row in enumerate(proposed[key][offset:], start=offset + 1):
            source = row.get("source")
            if not isinstance(source, str) or not source.strip():
                raise LbError(
                    f"route evidence {key} record {index} source must be a nonempty string",
                    EXIT_REFUSED,
                )
            if key == "observations":
                row = _with_observation_id(run_id, row)
                identity = row["id"]
                if isinstance(identity, str):
                    prior = by_id.get(identity)
                    if prior is not None and unified.encode(prior) == unified.encode(row):
                        continue
                    by_id[identity] = row
            rows.append(row)
        active_records(key, rows)
        merged[key] = rows
    return merged


def bound_thinking(doc, identity, thinking):
    path = safe_path(doc.root, thinking, field="--thinking")
    unified.companion_key(doc.root, doc.path, path, identity, thinking)
    return path


def read_bound_evidence(doc, identity, *, on_format_error=None):
    base = state.project(doc.path, doc.root)
    if doc.path.relative_to(base).as_posix() != identity["log_path"]:
        raise LbError("route evidence requires the run's Logbook", EXIT_REFUSED)
    evidence = []
    field = "identity.document_paths"
    for name in identity["document_paths"]:
        if name == identity["log_path"]:
            continue
        path = state.project_file(base, name, field)
        if path != base / name:
            raise path_error(field, name, base, "bound document path changed")
        value = parse_evidence(
            _read_thinking(base, path, field, name).decode(),
            path=path,
            on_format_error=on_format_error,
        )
        if value is not None:
            evidence.append(value)
    if len(evidence) == 1 and evidence[0]["run_ref"] == identity["run_id"]:
        return evidence[0]
    return None


def _read_thinking(base, path, field, original):
    try:
        return state.read_regular(base, path)
    except OSError as exc:
        raise path_error(field, original, base, f"cannot read bound document: {exc}") from exc


def current_records(records, task_id, route_ref, scope_ref):
    return [
        row
        for row in records
        if (
            (
                row.get("scope") == task_id
                and scope_ref is not None
                and row.get("route_ref") == scope_ref
            )
            or (
                row.get("scope") in (None, "route")
                and row.get("route_ref") == route_ref
            )
        )
        and isinstance(row.get("source"), str)
        and row["source"].strip()
    ]


def update_evidence(doc, thinking, proposed, dry_run=False):
    from logbook_cli.repository import edit_document, markdown_with_history, sync_status

    _, run = unified.locate(doc.root, doc.path, required=True)
    path = bound_thinking(doc, run["identity"], thinking)
    data = _read_thinking(doc.root, path, "--thinking", thinking)
    target = markdown_with_history(data, path, doc.root, run)
    target.sync_status = sync_status(target, run)
    previous = parse_evidence(target.text, path=path)
    value = merge_evidence(previous, proposed, run["identity"]["run_id"])
    first_new = len(previous["observations"]) if previous is not None else 0
    base = state.project(doc.path, doc.root)
    field = "observations.inputs"
    observations = value["observations"]
    source_document = None
    for row in observations[first_new:]:
        if "supersedes_legacy" in row:
            old = observations[row["supersedes_legacy"] - 1]
            task, _, _ = task_identity.lookup(doc, row["task_id"])
            current = task_identity.criteria(task)
            if old["criteria_digest"] == current or row["criteria_digest"] != current:
                raise LbError(
                    "legacy replacement requires a stale predecessor and a replacement "
                    "matching the current Task criteria",
                    EXIT_REFUSED,
                )
            source_document = doc
        inputs = row.get("inputs", {})
        if not isinstance(inputs, dict):
            raise LbError(
                f"{field} (root {base}): expected a map of project-relative file keys",
                EXIT_REFUSED,
            )
        for name in inputs:
            state.project_relative_path(base, name, field)
    changed = replace_evidence(target.text, value)
    return edit_document(target, changed, dry_run, source_document=source_document)


def _legacy_scope(row):
    return unified.encode({
        key: row[key] for key in LEGACY_OBSERVATION_SCOPE if key in row
    })


def _legacy_predecessor(row, records, position, replaced):
    reference = row["supersedes_legacy"]
    error = LbError(
        "legacy replacement requires an earlier active ID-less ready Task "
        "observation in the same scope with a different criteria digest",
        EXIT_REFUSED,
    )
    if (
        "supersedes" in row
        or "id" not in row
        or not 1 <= reference < position
        or reference in replaced
    ):
        raise error
    old = records[reference - 1]
    if (
        "id" in old
        or old.get("status") != "ready"
        or row.get("status") != "ready"
        or row.get("scope") == "route"
        or not isinstance(row.get("task_id"), str)
        or not row["task_id"].strip()
        or not isinstance(row.get("route_ref"), str)
        or not row["route_ref"].strip()
        or _legacy_scope(row) != _legacy_scope(old)
        or not all(
            isinstance(digest, str) and CRITERIA_DIGEST.fullmatch(digest)
            for digest in (old.get("criteria_digest"), row.get("criteria_digest"))
        )
        or row["criteria_digest"] == old["criteria_digest"]
    ):
        raise error
    return reference


def active_records(kind, records):
    scope_keys = {
        "confirmations": ("scope",),
        "observations": OBSERVATION_SCOPE,
        "grants": ("scope", "task_id", "actor", "action"),
    }[kind]
    active = []
    by_id = {}
    replaced = set()
    legacy_lineage = set()
    for position, row in enumerate(records, start=1):
        if kind == "observations":
            _validate_observation(row)
        identity = row.get("id")
        predecessor = row.get("supersedes")
        if "id" in row and (not isinstance(identity, str) or not identity.strip()):
            raise LbError("invalid route evidence record ID", EXIT_REFUSED)
        if (
            kind == "observations"
            and "supersedes_legacy" in row
            and type(row["supersedes_legacy"]) is not int
        ):
            raise LbError("legacy replacement reference must be an integer", EXIT_REFUSED)
        if identity is not None and identity in by_id:
            if records[by_id[identity] - 1] != row:
                raise LbError(
                    "route evidence record ID already has different content",
                    EXIT_REFUSED,
                )
            continue
        if kind == "observations" and "supersedes_legacy" in row:
            replaced.add(_legacy_predecessor(row, records, position, replaced))
            legacy_lineage.add(position)
        elif "supersedes" in row:
            if (
                identity is None
                or not isinstance(predecessor, str)
                or predecessor not in by_id
                or by_id[predecessor] in replaced
                or any(
                    row.get(key) != records[by_id[predecessor] - 1].get(key)
                    for key in scope_keys
                )
            ):
                raise LbError(
                    "route evidence replacement must identify an active record in the same scope",
                    EXIT_REFUSED,
                )
            prior_position = by_id[predecessor]
            if prior_position in legacy_lineage:
                if _legacy_scope(row) != _legacy_scope(records[prior_position - 1]):
                    raise LbError(
                        "legacy observation successors must stay in the same scope",
                        EXIT_REFUSED,
                    )
                legacy_lineage.add(position)
            replaced.add(prior_position)
        if identity is not None:
            by_id[identity] = position
        active.append((position, row))
    return [row for position, row in active if position not in replaced]
