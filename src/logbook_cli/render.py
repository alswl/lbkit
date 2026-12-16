"""CLI presentation, kept outside use cases and command declarations."""

import json
from collections import Counter

from logbook_cli.services.common import Result


def json_output(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def render(result: Result, as_json: bool, view: str = "default") -> None:
    value = result.value
    if as_json:
        print(json_output(value), end="")
    elif result.text is not None:
        print(result.text, end="")
    elif view == "list":
        assert isinstance(value, dict)
        for path in value["logbooks"]:
            print(f"{path}:1: LOGBOOK: discovered")
    elif view == "check":
        assert isinstance(value, dict)
        for item in value["diagnostics"]:
            render_diagnostic(item)
        if not value["logbooks"]:
            print("No logbooks checked.")
        for logbook in value["logbooks"]:
            print(f"{logbook['path']}: Structure {logbook['structure']['status']}")
            render_link_conclusions(logbook["link_conclusions"])
    elif view == "closeout":
        assert isinstance(value, dict)
        render_closeout(value)
    elif view == "tasks":
        assert isinstance(value, list)
        for row in value:
            print(f"{row['path']}:{row['line']}: [{row['state']}] {row['text']}")
    elif view == "next":
        if value is not None:
            assert isinstance(value, dict)
            print(
                f"{value['stage']}:{value['line']}: [{value['state']}] {value['text']}"
            )
    elif view == "extract":
        assert isinstance(value, dict)
        for item in value["candidates"]:
            mark = "x" if item["done"] else " "
            print(f"[{mark}] {item['action']}: {item['raw']}  ({item['source']})")
            for path in item["work_packages"]:
                print("    wp: " + path)
            for diagnostic in item["diagnostics"]:
                print("    diagnostic: " + diagnostic)
    elif view == "usage":
        assert isinstance(value, dict)
        for (skill, cwd), n in Counter(
            (e["skill"], e["cwd"]) for e in value["events"]
        ).most_common():
            print(f"{n:4} {skill}  {cwd}")
    else:
        print(json_output(value), end="")


def render_diagnostic(item: dict) -> None:
    print(
        f"{item['path']}:{item['line']}: {item['code']}: "
        f"[{item['severity']}/{item['category']}] {item['message']}"
    )


def render_link_conclusions(conclusions: dict) -> None:
    path_descriptions = {
        "exists": "path exists",
        "missing": "path missing",
        "outside-root": "outside root",
        "unreadable": "path could not be inspected",
        "unobserved": "external",
    }
    for key, heading in (
        ("verified_valid", "Verified valid"),
        ("verified_invalid", "Verified invalid"),
        ("unverified", "Not checked / unverified"),
    ):
        links = conclusions[key]
        print(f"  {heading} ({len(links)})")
        for link in links:
            details = []
            if "required" in link:
                details.append("artifact" if link["required"] else "reference")
            details.append(path_descriptions[link["existence"]])
            if link["existence"] in {"exists", "unobserved"} and link["basis"] is not None:
                details.append(f"recorded observation: {link['outcome']}")
            print(
                f"    line {link['line']}: [{link['label']}]({link['target']}) "
                f"({', '.join(details)})"
            )


def render_closeout(value: dict) -> None:
    print(f"Closeout for {value['state']['path']} (scope: {value['scope']})")
    structure = value["structure"]
    print(f"Structure {structure['status']} (whole logbook)")
    for item in structure["diagnostics"]:
        render_diagnostic(item)
    render_link_conclusions(value["link_conclusions"])
    delivery = value["delivery"]
    print("Delivery links ready: " + ("yes" if delivery["delivery_ready"] else "no"))
    for error in delivery["errors"]:
        print(f"  Invalid link observation: {error['reason']}")
    checklist = value["checklist"]
    print(
        f"Checklist: {checklist['accepted']} accepted, "
        f"{checklist['dispositioned']} dispositioned, "
        f"{len(checklist['open'])} open / {checklist['total']} total"
    )
    for task in checklist["open"]:
        owner = " [human]" if task["human"] else ""
        print(f"  line {task['line']}: {task['text']}{owner}")
    render_closeout_metrics(value["metrics"])
    print(f"Runtime cleanup: {value['runtime_cleanup']}")
    print(f"Decision: {value['decision']}")


def render_closeout_metrics(metrics: dict) -> None:
    coverage = metrics["coverage"]
    reason = f" ({metrics['reason']})" if "reason" in metrics else ""
    print(f"Metrics coverage: {coverage}{reason}")
    if metrics.get("run_ids"):
        print(f"  Available run IDs: {', '.join(metrics['run_ids'])}")
    if "event_count" not in metrics:
        return

    print(f"  Run: {metrics['run_id']} ({metrics['event_count']} events)")
    wall = metrics["wall_seconds"]
    wall_gap = "scope start or end time missing"
    if wall is None:
        interval_gap = wall_gap
    elif coverage != "complete":
        interval_gap = f"event coverage is {coverage}"
    else:
        interval_gap = "wait or interruption endpoints incomplete"
    for key, label in (
        ("wall_seconds", "Elapsed"),
        ("wait_seconds", "Wait"),
        ("interruption_seconds", "Interruption"),
        ("unavailable_union_seconds", "Combined unavailable intervals"),
        ("remaining_wall_seconds", "Remaining wall time"),
    ):
        value = metrics[key]
        gap = wall_gap if key == "wall_seconds" else interval_gap
        duration = f"{value} s" if value is not None else f"unknown ({gap})"
        print(f"  {label}: {duration}")
    if metrics["unavailable_union_seconds"] is None:
        known = metrics["known_interval_seconds"]
        print(
            f"  Known interval seconds: wait {known['wait']}, "
            f"interruption {known['interruption']}, combined {known['union']}"
        )

    interactions = metrics["human_interactions"]
    total = interactions["total"]
    if total is None:
        total = f"unknown (event coverage is {coverage}, {interactions['known_total']} known)"
    counts = ", ".join(
        f"{category}: {count}"
        for category, count in interactions["known_categories"].items()
    )
    print(f"  Human interactions: {total} ({counts})")

    first_pass = metrics["first_pass"]
    numerator = first_pass["numerator"]
    denominator = first_pass["denominator"]
    rate = first_pass["rate"]
    if numerator is None:
        numerator = f"unknown ({first_pass['known_numerator']} known)"
    if rate is not None:
        rate_text = f"{rate:.2%}"
    elif denominator == 0:
        rate_text = "rate unknown: no recorded first outcomes"
    elif first_pass["numerator"] is None:
        rate_text = "rate unknown: incomplete first-pass outcomes"
    else:
        rate_text = f"rate unknown: event coverage is {coverage}"
    print(f"  First pass: {numerator}/{denominator} ({rate_text})")


def emit_jsonl(value) -> None:
    """Emit one durable locator, without the ordinary result renderer's framing."""
    print(json.dumps(value, separators=(",", ":")), flush=True)
