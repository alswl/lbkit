"""Normalize scoped schedule inputs. No resource declaration grants authority."""

import json
from pathlib import PurePosixPath

from logbook_cli import state
from logbook_cli.document import EXIT_USAGE, LbError, safe_path


def read_resources(doc, file, route_ref, task_ids):
    if file is None:
        return {}, "resources_missing"
    path = safe_path(doc.root, file, field="--resources")
    try:
        raw = state.read_regular(doc.root, path, limit=1024 * 1024)
        if len(raw) > 1024 * 1024:
            raise ValueError
        value = json.loads(raw, object_pairs_hook=state.unique_object)
        if (
            not isinstance(value, dict)
            or set(value) != {"route_ref", "tasks"}
            or not isinstance(value["tasks"], list)
        ):
            raise ValueError
        if not route_ref or value["route_ref"] != route_ref:
            return {}, "resources_stale"
        result = {}
        for item in value["tasks"]:
            key = item["task_id"]
            if key not in task_ids or key in result:
                return {}, "resources_ambiguous"
            result[key] = item
        return result, None
    except (KeyError, TypeError, ValueError) as exc:
        raise LbError("invalid resource declaration", EXIT_USAGE) from exc


def clean_name(value):
    return (
        isinstance(value, str)
        and value.strip() == value
        and value
        and value.isprintable()
    )


def normalize(item, machine, directory):
    if (
        not item
        or set(item)
        != {"task_id", "machine", "source", "complete", "reads", "writes", "exclusive"}
        or not clean_name(machine)
        or item["machine"] != machine
        or item["complete"] is not True
        or not clean_name(item["source"])
        or not clean_name(directory)
    ):
        return None
    base = PurePosixPath(directory)
    if not base.is_absolute() or ".." in base.parts or directory.startswith("//"):
        return None
    result = {"machine": machine}
    for kind in ("reads", "writes", "exclusive"):
        names = item[kind]
        if not isinstance(names, list) or not all(clean_name(s) for s in names):
            return None
        if kind == "exclusive":
            result[kind] = {s.casefold() for s in names}
            continue
        paths = set()
        for name in names:
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name:
                return None
            paths.add(PurePosixPath(str(base / path).casefold()))
        result[kind] = paths
    return result


def conflict(left, right):
    if left["exclusive"] & right["exclusive"]:
        return "exclusive"
    if left["machine"] == right["machine"]:
        for writer, other in ((left, right), (right, left)):
            if any(
                a.is_relative_to(b) or b.is_relative_to(a)
                for a in writer["writes"]
                for b in other["reads"] | other["writes"]
            ):
                return "path"
    return None
