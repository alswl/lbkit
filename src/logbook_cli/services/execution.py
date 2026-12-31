"""Record caller-attributed facts; never perform runtime handoff operations."""

import copy
import json

from logbook_cli import execution, execution_facts
from logbook_cli.document import EXIT_REFUSED, LbError, safe_path
from logbook_cli.services.common import Result, load


def context(root, log):
    return Result(execution.view(load(root, log, load_dependencies=False)))


def record(root, log, input_file, token, dry_run):
    doc = load(root, log, load_dependencies=False)
    try:
        payload = json.loads(
            safe_path(doc.root, input_file, field="--input-file").read_text(),
            object_pairs_hook=execution.unique_keys,
        )
    except ValueError as exc:
        raise LbError("invalid execution record JSON", EXIT_REFUSED) from exc
    if (
        not isinstance(payload, dict)
        or set(payload) - {"name", "thinking", "advancement", "captain", "facts"}
        or not isinstance(payload.get("facts"), list)
    ):
        execution_facts.refuse(
            "record requires facts and optional execution identity; phases and verified flags are not input"
        )
    with execution.writer(doc, dry_run):
        _, _, old = execution.read(doc)
        if old is None:
            if "thinking" not in payload:
                execution_facts.refuse("initial record requires thinking")
            value = execution.initial(
                doc,
                load(root, payload["thinking"]),
                payload.get("name"),
                payload.get("advancement"),
                payload.get("captain"),
            )
        else:
            value = copy.deepcopy(old)
            identity_fields = (
                ("name", "advancement")
                if doc.markdown_authority
                else ("name", "advancement", "captain")
            )
            for key in identity_fields:
                if key in payload and payload[key] != old[key]:
                    execution_facts.refuse(
                        "execution identity differs; do not replace existing advancement"
                    )
            if (
                "thinking" in payload
                and load(root, payload["thinking"]).path
                != execution.project(doc) / old["thinking"]
            ):
                execution_facts.refuse("Thinking binding differs")
        for fact in payload["facts"]:
            if not isinstance(fact, dict):
                execution_facts.refuse("fact must be an object")
            prior = next((f for f in value["facts"] if f["id"] == fact.get("id")), None)
            if prior is not None:
                # An idempotent request can omit the CLI-derived identity.
                old_scope = prior.get("local_scope", {})
                if "identity" in old_scope and isinstance(
                    fact.get("local_scope"), dict
                ):
                    fact["local_scope"].setdefault("identity", old_scope["identity"])
                if prior != fact:
                    execution_facts.refuse(
                        "fact ID already exists with different content"
                    )
                continue
            execution_facts.validate_new_fact(fact, value["facts"])
            if fact["kind"] == "takeover" and "local_scope" in fact:
                from logbook_cli.local_scope import pin

                pin(doc, fact["local_scope"])
            if fact["kind"] == "handoff":
                release = execution_facts.referenced(
                    value["facts"], fact["release_id"], "delegation-release"
                )
                if release["scope"] == "task":
                    if not doc.markdown_authority:
                        execution_facts.refuse("Task handoff requires a Run")
                    from logbook_cli import unified

                    _, run = unified.locate(doc.root, doc.path, required=True)
                    execution_facts.validate_handoff_operation(
                        fact,
                        release,
                        {
                            "tasks": run["execution"]["tasks"],
                            "operations": {op["id"]: op for op in value["operations"]},
                        },
                    )
            if fact["kind"] == "delegation-release" and fact["scope"] == "task":
                if not doc.markdown_authority:
                    execution_facts.refuse("Task release requires a Run")
                from logbook_cli.task_identity import lookup

                lookup(doc, fact["task_id"])
            if fact["kind"] == "business-action":
                op = next(
                    (
                        op
                        for op in value["operations"]
                        if op["id"] == fact["operation_id"]
                    ),
                    None,
                )
                if (
                    op
                    and op["request"].get("delivery") == "herdr_claim"
                    and fact["outcome"] == "started"
                ):
                    execution_facts.refuse(
                        "Herdr bridge start must be recorded by native pickup"
                    )
                if (
                    op
                    and op.get("legacy_attempt_ids")
                    and fact["outcome"] == "not_started"
                ):
                    execution_facts.refuse(
                        "no-start evidence conflicts with a retained terminal Attempt"
                    )
                if (
                    op is None
                    or op["provenance"] == "takeover"
                    or op["request"].get("action") == "self-check"
                    or op["outcome"] != "submitted"
                    or any(
                        previous["kind"] == "business-action"
                        and previous["operation_id"] == fact["operation_id"]
                        for previous in value["facts"]
                    )
                ):
                    execution_facts.refuse(
                        "business-action evidence requires an unresolved submitted delivery"
                    )
            if fact["kind"] == "transport-resolution":
                matches = [
                    op for op in value["operations"] if op["id"] == fact["operation_id"]
                ]
                if (
                    len(matches) != 1
                    or matches[0]["outcome"] != "unknown"
                    or matches[0]["provenance"] == "takeover"
                ):
                    execution_facts.refuse(
                        "only an unknown transport operation can be reconciled"
                    )
                matches[0].update(
                    outcome=fact["outcome"],
                    receipt={"evidence_ref": fact["source"]["ref"]}
                    if fact["outcome"] == "submitted"
                    else None,
                    provenance="caller_reported_runtime_observation",
                )
            value["facts"].append(fact)
        bind_captain = doc.markdown_authority and "captain" in payload
        if bind_captain:
            value["captain"] = payload["captain"]
        return Result(
            execution.write(
                doc, value["name"], value, token, dry_run, bind_captain=bind_captain
            )
        )
