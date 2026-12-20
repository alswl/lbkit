"""Build read-only Stage views from one reviewed Activity mapping."""

import html
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

from logbook_cli import overview_presenter as presenter
from logbook_cli import state, views
from logbook_cli.commands.common import query_gap, query_scope
from logbook_cli.document import EXIT_PATH, LbError, safe_path
from logbook_cli.services.common import query_snapshot

SCRIPTS = Path(__file__).resolve().parents[3] / "skills/lb-overview/scripts"


def ordered(text, rows):
    """Require the visible identity, status and evidence in source order."""
    cursor = 0
    for row in rows:
        marker = re.search(r"(?<![\w-])" + re.escape(row["id"]) + r"(?![\w-])", text)
        if not marker or marker.start() < cursor:
            return False
        cursor = marker.end()
        for field in ("status", "evidence"):
            pos = text.find(row[field], cursor)
            if pos < 0:
                return False
            cursor = pos + len(row[field])
    return True


def escape_label(value):
    return "".join(
        {"<": "#60;", ">": "#62;", '"': "#quot;", ";": "#59;", "&": "#38;"}.get(c, c)
        for c in value
    )


def diagram(stage):
    rows = stage["activities"]
    lanes = {}
    for row in rows:
        for name in (row.get("from"), row.get("to")):
            if name and name not in lanes:
                lanes[name] = f"L{len(lanes)}"
    lines = ["sequenceDiagram"] if lanes else ["flowchart TD"]
    for name, key in lanes.items():
        lines.append(f"  participant {key} as {escape_label(name)}")
    for i, row in enumerate(stage["activities"]):
        fields = [row["id"], row["status"], row["action"], row["evidence"]]
        if row.get("note"):
            fields.extend([row["lane"], row["note"]])
        label = escape_label(" · ".join(fields))
        if not lanes:
            lines.append(f'  N{i}["{label}"]')
        elif row.get("note"):
            key = lanes.get(row["from"] or row["to"])
            target = key or ("L0" if len(lanes) == 1 else f"L0,L{len(lanes) - 1}")
            lines.append(f"  Note over {target}: {label}")
        else:
            lines.append(f"  {lanes[row['from']]}->>{lanes[row['to']]}: {label}")
    return "\n".join(lines)


def validate(mapping, route):
    stages = presenter.require_list(mapping, "stages")
    if len(stages) != len(route):
        raise ValueError("Incomplete route")
    note = 0
    for stage, (title, tasks) in zip(stages, route):
        if stage["title"] != title:
            raise ValueError("Stage order changed")
        positions = {task["id"]: idx for idx, task in enumerate(tasks)}
        if None in positions or len(positions) != len(tasks):
            raise ValueError("Ambiguous tasks")
        rows = presenter.require_list(stage, "activities")
        previous = -1
        for row in rows:
            presenter.require_text(
                row, ("id", "task", "status", "lane", "action", "evidence")
            )
            index = positions.get(row["task"], -1)
            if index < 0 or index < previous or row.get("stage", title) != title:
                raise ValueError("Task out of order or wrong Stage")
            previous = index
            location = tasks[index]["locator"]
            if "locator" in row and row["locator"] not in (
                location,
                f"{location['path']}:{location['line']}",
            ):
                raise ValueError("Locator changed")
            row.update(
                stage=title,
                locator=location,
                location=f"{location['path']}:{location['line']}",
            )
            for key in ("from", "to"):
                if row.get(key) is not None:
                    presenter.require_text(row, (key,))
                else:
                    row[key] = None
            row.pop("note", None)
            if not row["from"] or not row["to"]:
                note += 1
                row["note"] = f"Note {note}: unknown endpoint"
        if set(positions) != {r["task"] for r in rows}:
            raise ValueError("Missing activity")
        source = stage.get("mermaid")
        if source is None:
            stage["mermaid"] = diagram(stage)
        elif not isinstance(source, str) or re.search(
            r"%%\{|^\s*(?:click|link)\s|\x00", source, re.I | re.M
        ):
            raise ValueError("Unsafe source")
    presenter.validate_mapping(mapping)


def render_text(runtime, source):
    if not runtime:
        return None
    try:
        result = subprocess.run(
            ["node", str(SCRIPTS / "render-text.mjs"), runtime, "/dev/stdin"],
            input=source,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        return None
    return result.stdout if result.returncode == 0 else None


def stage_text(stage, width):
    args = SimpleNamespace(activity=None, stage=None, width=width)
    return "\n".join(
        presenter.terminal_lines(dict(title="", stages=[stage]), args)
    ).strip()


def overview(root, log, *, input_file, fmt, activity, width):
    doc = query_snapshot(root, log).doc
    mapping = state.decode_json(safe_path(doc.root, input_file).read_bytes())
    tasks = views.query_tasks(doc)
    stages = [s.title for s in doc.stages if s.is_delivery]
    if len(set(stages)) != len(stages) or any(t["identity_gap"] for t in tasks):
        raise LbError("ambiguous stages", EXIT_PATH)
    route = [(title, [t for t in tasks if t["stage"] == title]) for title in stages]
    validate(mapping, route)
    scope = query_scope(doc)
    if activity is not None:
        for stage in mapping["stages"]:
            for row in stage["activities"]:
                if row["id"].casefold() == activity.casefold():
                    scope["task_id"] = row["task"]
                    return dict(
                        scope=scope,
                        decision="lookup",
                        sources=[row["locator"]],
                        gaps=[],
                        activity=row,
                        text=stage_text({**stage, "activities": [row]}, width),
                    )
        raise LbError("missing activity", EXIT_PATH)
    runtime = os.environ.get("LB_OVERVIEW_RUNTIME")
    if runtime and not Path(runtime).is_absolute():
        runtime = None
    asset = (
        Path(runtime) / "node_modules/mermaid/dist/mermaid.min.js" if runtime else None
    )
    outcomes = []
    template = SCRIPTS / "preview.html"
    gaps = []
    sections = []
    for stage in mapping["stages"]:
        source = stage["mermaid"]
        rows = stage["activities"]
        fallback = stage_text(stage, width)
        status = "source"
        output = source
        if not ordered(
            html.unescape(
                source.replace("#quot;", '"')
                .replace("#59;", ";")
                .replace("#38;", "&")
                .replace("#60;", "<")
                .replace("#62;", ">")
            ),
            rows,
        ):
            status = "fallback"
        elif fmt == "text":
            rendered = render_text(runtime, source)
            if (
                rendered
                and ordered(rendered, rows)
                and all(
                    sum(map(presenter.cell_width, line)) <= width
                    for line in rendered.splitlines()
                )
            ):
                status = "rendered"
                output = rendered.rstrip()
                for row in rows:
                    if row.get("note") and row["note"] not in output:
                        output += "\n" + row["id"] + " " + row["note"]

            else:
                status = "fallback"
        elif fmt == "html":
            status = (
                "browser"
                if asset and asset.is_file() and template.is_file()
                else "fallback"
            )
        if status == "fallback":
            gaps.append(
                query_gap("stage_fallback", stage["title"], next_action="read_text")
            )
            output = fallback
        outcomes.append(dict(stage=stage["title"], status=status))
        if fmt == "mermaid":
            notes = "\n".join("%% " + line for line in fallback.splitlines())
            output = (source if status != "fallback" else diagram(stage)) + "\n" + notes
            sections.append(f"%% {stage['title']} [{status}]\n{output}")
        else:
            sections.append(
                f"[{status}]\n{output}"
                if status == "fallback"
                else f"{stage['title']} [{status}]\n{output}"
            )
    mapping["stage_outcomes"] = outcomes
    text = "\n\n".join(sections)
    if fmt == "html":
        if asset and asset.is_file() and template.is_file():
            text = presenter.html_document(mapping, asset, template.read_text())
        else:
            text = (
                '<!doctype html><meta charset="utf-8"><pre>'
                + html.escape(text)
                + "</pre>"
            )
    return dict(
        scope=scope,
        decision="fallback" if gaps else "present",
        sources=[scope["log_path"], input_file],
        gaps=gaps,
        title=mapping["title"],
        summary=mapping.get("summary", ""),
        lang=mapping["lang"],
        stages=mapping["stages"],
        stage_outcomes=outcomes,
        text=text,
    )
