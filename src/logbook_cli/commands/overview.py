"""Present validated Activity mappings in the requested CLI format."""

import html
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

from logbook_cli import overview_presenter as presenter
from logbook_cli.commands.query_output import query_output
from logbook_cli.query_contract import query_gap
from logbook_cli.services.overview import diagram, ordered

SCRIPTS = Path(__file__).resolve().parents[3] / "skills/lb-overview/scripts"


def render_text(runtime, source):
    if not runtime:
        return None
    try:
        result = subprocess.run(
            ["node", str(SCRIPTS / "render-text.mjs"), runtime, "-"],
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


def present(data, *, fmt, width):
    if "activity" in data:
        data = dict(data)
        stage = data.pop("stage")
        return query_output(data, stage_text(stage, width))
    scope = data["scope"]
    mapping = data["mapping"]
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
    data = dict(
        scope=scope,
        decision="fallback" if gaps else "present",
        sources=data["sources"],
        gaps=gaps,
        title=mapping["title"],
        summary=mapping.get("summary", ""),
        lang=mapping["lang"],
        stages=mapping["stages"],
        stage_outcomes=outcomes,
    )
    return query_output(data, text)
