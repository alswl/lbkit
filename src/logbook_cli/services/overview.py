"""Build read-only Stage views from one reviewed Activity mapping."""

import re

from logbook_cli import overview_presenter as presenter
from logbook_cli import state, views
from logbook_cli.document import safe_path
from logbook_cli.query_contract import QueryFailure, query_scope
from logbook_cli.services.common import query_snapshot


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


def overview(root, log, *, input_file, activity):
    doc = query_snapshot(root, log).doc
    mapping = state.decode_json(safe_path(doc.root, input_file).read_bytes())
    tasks = views.query_tasks(doc)
    stages = [s.title for s in doc.stages if s.is_delivery]
    if len(set(stages)) != len(stages) or any(t["identity_gap"] for t in tasks):
        raise QueryFailure("missing_or_ambiguous")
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
                        stage={**stage, "activities": [row]},
                    )
        raise QueryFailure("missing_or_ambiguous")
    return dict(scope=scope, sources=[scope["log_path"], input_file], mapping=mapping)
