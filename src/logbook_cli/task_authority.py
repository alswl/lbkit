"""Task execution policy, separate from assignment and business access control."""

import re
from datetime import datetime, timezone

from markdown_it import MarkdownIt

from logbook_cli import execution_facts as facts

OPERATIONS = ("read", "edit", "test", "deploy", "push", "review", "decide")
ROLES = ("captain", "sailor", "admiral")
SCOPE_ROLES = {"joint": "captain", "coordination": "captain", "review": "sailor"}


def repositories(task):
    """Use bare responsibility markers, excluding link text, targets and code."""
    inline = MarkdownIt().parseInline(task.text)[0].children or ()
    inside_link = False
    names = set()
    for token in inline:
        if token.type in {"link_open", "link_close"}:
            inside_link = token.type == "link_open"
        elif token.type == "text" and not inside_link:
            names.update(re.findall(r"(?<!\S)@([\w.-]+)", token.content))
    return sorted(names)


def instant(value):
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is not None:
            return parsed
    except (TypeError, ValueError):
        pass
    facts.refuse("authority timestamps require ISO 8601 with a UTC offset")


def now():
    return datetime.now(timezone.utc)


def string_list(value):
    if not isinstance(value, list) or not value:
        facts.refuse("authority scope requires a nonempty list")
    for item in value:
        facts.text(item)
    if len(set(value)) != len(value):
        facts.refuse("duplicate authority scope entry")


def validate_event(event, prior):
    if not isinstance(event, dict):
        facts.refuse("authority event must be an object")
    shape = {
        "scope": "scope repositories subject_id session_id operations excluded_subjects",
        "grant": "subject_id session_id repositories operations expires_at",
        "revoke": "grant_id",
        "result": "ref actor subject_id operation repositories performed_at",
    }
    kind = event.get("kind")
    if not isinstance(kind, str) or kind not in shape:
        facts.refuse("unknown Task authority event")
    facts.fields(event, "id kind basis " + shape[kind])
    for key in ("id", "basis"):
        facts.text(event[key])
    if any(entry["event"]["id"] == event["id"] for entry in prior):
        facts.refuse("Task authority event ID already exists")
    if kind == "revoke":
        facts.text(event["grant_id"])
        target = next(
            (
                item["event"]
                for item in prior
                if item["event"]["id"] == event["grant_id"]
            ),
            {},
        )
        if target.get("kind") != "grant" or any(
            entry["event"].get("grant_id") == event["grant_id"] for entry in prior
        ):
            facts.refuse("revocation requires a current Task grant")
        return
    repos = event["repositories"]
    permits_empty = kind == "result" or event.get("scope") == "coordination"
    if repos != [] or not permits_empty:
        string_list(repos)
    facts.text(event["subject_id"])
    if kind == "result":
        facts.text(event["ref"])
        if event["actor"] not in ROLES or event["operation"] not in OPERATIONS:
            facts.refuse("invalid result actor or operation")
        instant(event["performed_at"])
        return
    facts.text(event["session_id"])
    string_list(event["operations"])
    if any(action not in OPERATIONS for action in event["operations"]):
        facts.refuse("unknown Task operation")
    if kind == "scope":
        if event["scope"] not in tuple(SCOPE_ROLES):
            facts.refuse("unknown authority scope")
        if event["excluded_subjects"] != []:
            string_list(event["excluded_subjects"])
        if (
            (event["scope"] == "joint" and len(repos) < 2)
            or (event["scope"] == "coordination" and repos)
            or (event["scope"] == "review" and len(repos) != 1)
        ):
            facts.refuse("invalid repositories for authority scope")
        if event["scope"] == "review" and (
            event["operations"] != ["review"]
            or not event["excluded_subjects"]
            or event["subject_id"] in event["excluded_subjects"]
        ):
            facts.refuse(
                "review scope requires an independent reviewer and implementer exclusions"
            )
    else:
        if any(action in {"review", "decide"} for action in event["operations"]):
            facts.refuse(
                "Captain grants cannot supply independent review or human approval"
            )
        instant(event["expires_at"])


def effective_scope(task, journal):
    repos = repositories(task)
    entry = next(
        (entry for entry in reversed(journal) if entry["event"]["kind"] == "scope"),
        None,
    )
    event = entry["event"] if entry else None
    scope = None
    if task.human:
        role, kind, reason = "admiral", "human", "HUMAN_DECISION"
    elif event and sorted(event["repositories"]) == repos:
        scope = event
        role, kind, reason = (
            SCOPE_ROLES[event["scope"]],
            "single_repo" if event["scope"] == "review" else event["scope"],
            {
                "joint": "JOINT_OPERATION",
                "coordination": "COORDINATION",
                "review": "INDEPENDENT_REVIEW",
            }[event["scope"]],
        )
    elif len(repos) == 1:
        role, kind, reason = "sailor", "single_repo", "SINGLE_REPOSITORY"
    else:
        role, kind, reason = None, "unknown", "EXECUTION_SCOPE_UNKNOWN"
    return repos, kind, role, reason, scope


def grants_at(journal, repos, at):
    visible = [
        entry["event"] for entry in journal if instant(entry["recorded_at"]) <= at
    ]
    revoked = {event["grant_id"] for event in visible if event["kind"] == "revoke"}
    return [
        event
        for event in visible
        if event["kind"] == "grant"
        and event["id"] not in revoked
        and set(event["repositories"]) <= set(repos)
        and instant(event["expires_at"]) > at
    ]


def validate_journal(journal):
    if not isinstance(journal, list):
        facts.refuse("invalid Task authority journal")
    prior = []
    last = None
    for entry in journal:
        if (
            not isinstance(entry, dict)
            or set(entry) - {"assessment"}
            != {"event", "recorded_at", "criteria", "signature_sha256"}
            or any(
                not isinstance(entry[field], str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry[field])
                for field in ("criteria", "signature_sha256")
            )
        ):
            facts.refuse("invalid Task authority entry")
        recorded = instant(entry["recorded_at"])
        if last is not None and last > recorded:
            facts.refuse("Task authority journal timestamps are out of order")
        last = recorded
        validate_event(entry["event"], prior)
        if (entry["event"]["kind"] == "result") != ("assessment" in entry):
            facts.refuse("invalid Task authority assessment")
        if "assessment" in entry:
            assessment = entry["assessment"]
            if not isinstance(assessment, dict):
                facts.refuse("invalid Task authority verdict")
            status = assessment.get("status")
            if status not in ("authorized", "unauthorized", "unknown") or set(
                assessment
            ) != ({"status", "basis_ref"} if status == "authorized" else {"status"}):
                facts.refuse("invalid Task authority verdict")
            if status == "authorized":
                facts.text(assessment["basis_ref"])
        prior.append(entry)
