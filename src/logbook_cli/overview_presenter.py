"""Shared reviewed mapping and presentation helpers."""

import html
import json
import re
import unicodedata


def require_text(record, fields):
    if not isinstance(record, dict):
        raise ValueError("Expected an object in the overview mapping")
    for field in fields:
        value = record.get(field)
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value.splitlines()) != 1
            or any(unicodedata.category(character) == "Cc" for character in value)
        ):
            raise ValueError(f"Expected nonempty single-line text in {field}")


def require_list(record, field):
    value = record.get(field)
    if not isinstance(value, list):
        raise ValueError(f"Expected a list in {field}")
    return value


def read_overview(path):
    overview = json.loads(path.read_text(encoding="utf-8"))
    return validate_mapping(overview)


def validate_mapping(overview):
    require_text(overview, ("title", "lang"))
    if "summary" in overview:
        require_text(overview, ("summary",))
    stages = require_list(overview, "stages")
    if not stages:
        raise ValueError("Expected at least one Stage")
    identifiers = set()
    for stage in stages:
        require_text(stage, ("title",))
        source = stage.get("mermaid")
        headers = re.findall(
            r"^\s*(?:flowchart\b|graph\b|sequenceDiagram\b)",
            source if isinstance(source, str) else "",
            re.M,
        )
        if len(headers) != 1 or not re.match(
            r"\s*(?:flowchart\b|graph\b|sequenceDiagram\b)", source
        ):
            raise ValueError(
                f"{stage['title']} needs one unfenced Mermaid flowchart or sequence diagram"
            )
        for edge in require_list(stage, "dependencies"):
            require_text({"dependency": edge}, ("dependency",))
        for row in require_list(stage, "activities"):
            require_text(row, ("id", "task", "status", "lane", "action", "evidence"))
            key = row["id"]
            if (
                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", key)
                or key.upper() in identifiers
            ):
                raise ValueError(f"Invalid or repeated activity ID: {key}")
            identifiers.add(key.upper())
    return overview


def html_document(overview, asset, template):
    if not asset.is_file():
        raise ValueError("Mermaid bundle must be a local file")

    # A JSON script element is still parsed as HTML up to a literal closing tag.
    data = json.dumps(overview, ensure_ascii=False).replace("<", "\\u003c")
    document = template.replace(
        "__MERMAID_URL__", html.escape(asset.resolve().as_uri(), quote=True)
    )
    return document.replace("__OVERVIEW_JSON__", data)


def cell_width(character):
    if unicodedata.category(character) in {"Mn", "Me", "Cf"}:
        return 0
    return 2 if unicodedata.east_asian_width(character) in "WF" else 1


def wrap_cells(text, width, indent="   "):
    line = indent
    columns = len(indent)
    for character in text:
        size = cell_width(character)
        if columns + size > width:
            yield line
            line, columns = indent, len(indent)
        line += character
        columns += size
    yield line


def terminal_lines(overview, args):
    found = False
    if args.stage is not None and not 1 <= args.stage <= len(overview["stages"]):
        raise ValueError("Stage position is outside the overview")
    yield overview["title"]
    if overview.get("summary"):
        yield from wrap_cells(overview["summary"], args.width, "")
    for number, stage in enumerate(overview["stages"], 1):
        if args.stage is not None and args.stage != number:
            continue
        rows = stage["activities"]
        if args.activity:
            rows = [row for row in rows if row["id"].upper() == args.activity.upper()]
            if not rows:
                continue
        found = True
        yield ""
        yield from wrap_cells(stage["title"], args.width, "")
        if stage["dependencies"]:
            yield "Direct dependencies"
            for edge in stage["dependencies"]:
                yield from wrap_cells(edge, args.width)
        for index, row in enumerate(rows):
            branch = "└─ " if index == len(rows) - 1 else "├─ "
            yield from wrap_cells(
                f"{row['id']} [{row['status']}] {row['task']}", args.width, branch
            )
            for field in ("lane", "action", "evidence", "note", "location"):
                if field not in row:
                    continue
                yield from wrap_cells(row[field], args.width)
    if not found:
        raise ValueError("Activity not found in the selected Stages")
