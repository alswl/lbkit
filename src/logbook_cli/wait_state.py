"""Pure observation reduction; runtime observations never complete business Tasks."""

import copy
import hashlib
import json

QUESTION_GAP = (
    "The native question ID or revision is unavailable. Consecutive "
    "questions cannot be distinguished. Inspect and answer in the native UI."
)


def normalized(state):
    if state == "done":
        return "idle"
    return (
        state
        if state in {"working", "idle", "blocked", "unknown", "exited"}
        else "unknown"
    )


def initial(target):
    baseline = target.get("baseline", {})
    state = normalized(baseline.get("state", "unknown"))
    return {
        "binding": copy.deepcopy(target["binding"]),
        "state": state,
        "armed": state == "working",
        "sequence": 0,
        "reported": None,
        "observed": bool(baseline),
    }


def native_position(observation):
    terminal = observation.get("terminal_id")
    sequence = observation.get("state_change_seq")
    if (
        isinstance(terminal, str)
        and 0 < len(terminal) <= 512
        and (type(sequence) is int and 0 <= sequence < 2**64)
    ):
        return {"terminal_id": terminal, "state_change_seq": sequence}
    return None


def question_identity(question):
    if isinstance(question, dict) and all(
        isinstance(question.get(key), str) and bool(question[key].strip())
        for key in ("id", "revision")
    ):
        return {key: question[key] for key in ("id", "revision")}
    return None


def cursor_fields_valid(cursor, target):
    required = set(initial(target))
    optional = {"dispatch_id", "working_dispatch", "last_completion", "question_identity", "native_position", "native_completion"}
    if not required <= cursor.keys() <= required | optional:
        return False
    if "question_identity" in cursor and (
        question_identity(cursor["question_identity"]) != cursor["question_identity"]
        or cursor["question_identity"] is None
    ):
        return False
    return all(
        isinstance(cursor[key], str) and bool(cursor[key])
        for key in ("dispatch_id", "working_dispatch")
        if key in cursor
    ) and all(
        isinstance(cursor[key], dict) and native_position(cursor[key]) == cursor[key]
        for key in ("last_completion", "native_position", "native_completion")
        if key in cursor
    )


def dispatch_idle(context, position, completion, dispatch):
    baseline = dispatch["baseline"]
    if baseline is None:
        if (
            context["armed"]
            and context.get("working_dispatch") == dispatch["operation_id"]
        ):
            return "settled"
        return "observation_gap"
    if position is None or position["terminal_id"] != baseline["terminal_id"]:
        return "observation_gap"
    sequence = position["state_change_seq"]
    if sequence < baseline["state_change_seq"]:
        return "observation_gap"
    if sequence == baseline["state_change_seq"]:
        return None
    if completion:
        return "settled"
    return "observation_gap"


def event_id(binding, sequence, kind):
    identity = json.dumps([binding, sequence, kind], sort_keys=True)
    return hashlib.sha256(identity.encode()).hexdigest()


def observe(context, observation, *, dispatch=None):
    result = copy.deepcopy(context)
    # A retired binding must be explicitly replaced by the caller. A later
    # snapshot of the old identity cannot establish continuity across the gap.
    if result["reported"] in {"identity_changed", "exited"}:
        return result, []
    state = normalized(observation.get("state", "unknown"))
    position = native_position(observation)
    completion = (
        position is not None
        and type(observation.get("completion_seq")) is int
        and observation["completion_seq"] > 0
        and observation["completion_seq"] == position["state_change_seq"]
    )
    operation_id = dispatch["operation_id"] if dispatch is not None else None
    new_dispatch = operation_id is not None and operation_id != result.get(
        "dispatch_id"
    )
    question = question_identity(observation.get("question"))
    new_question = False
    if state != "blocked":
        result.pop("question_identity", None)
    kind = None
    dispatch_event = False
    correlation = "observed" if result["observed"] else "uncorrelated"
    if observation.get("binding") != result["binding"]:
        kind = "identity_changed"
        correlation = "lost"
        result["armed"] = False
    elif state == "working":
        result.update(armed=True, observed=True, reported=None)
        if new_dispatch:
            result["working_dispatch"] = operation_id
    elif state == "blocked":
        new_question = question is not None and question != result.get("question_identity")
        if (result["state"] != "blocked" or result["reported"] != "needs_input"
                or new_question):
            kind = "needs_input"
        if question is not None:
            result["question_identity"] = question
        result["armed"] = False
    elif state == "idle":
        if new_dispatch:
            kind = dispatch_idle(result, position, completion, dispatch)
            result["armed"] = False
            if kind is not None:
                result["dispatch_id"] = operation_id
                result.pop("working_dispatch", None)
                dispatch_event = True
                if kind == "observation_gap":
                    correlation = "lost"
                elif completion and position == result.get("last_completion"):
                    # An earlier sample saw the transition before receipt publication.
                    kind = None
        elif result["armed"]:
            kind = "settled"
            result["armed"] = False
        elif result["reported"] is None:
            kind = "observation_gap"
            correlation = "uncorrelated"
    elif state == "exited":
        kind = "exited"
        result["armed"] = False
    else:
        kind = "observation_gap"
        correlation = "lost"
        result["armed"] = False
    events = []
    if kind and (
        dispatch_event or new_question or not (result["reported"] == kind and result["state"] == state)
    ):
        if kind == "settled" and completion:
            result["last_completion"] = position
        result["sequence"] += 1
        events.append(
            {
                "event_id": event_id(result["binding"], result["sequence"], kind),
                "binding": copy.deepcopy(result["binding"]),
                "kind": kind,
                "state": state,
                "correlation": correlation,
                "observed_at": observation.get("observed_at"),
            }
        )
        if kind == "settled" and completion:
            events[-1]["native_completion"] = position
        if (
            kind == "settled" and dispatch_event and completion and dispatch["baseline"] is not None
            and 1 <= position["state_change_seq"] - dispatch["baseline"]["state_change_seq"] <= 2
        ):
            events[-1]["operation_id"] = operation_id
        if kind == "needs_input" and observation.get("question") is not None:
            events[-1]["question"] = copy.deepcopy(observation["question"])
        if kind == "needs_input" and question is None:
            events[-1]["capability_gap"] = QUESTION_GAP
        result["reported"] = kind
    result["state"] = state
    result["observed"] = True
    return result, events
