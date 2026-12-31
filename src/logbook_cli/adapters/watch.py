"""Per-target observation policy. Delivery and business deadlines live elsewhere."""

import asyncio
import math
import time

from logbook_cli.adapters import herdr
from logbook_cli.document import EXIT_USAGE, LbError


def policy(value, sessions=None):
    """Normalize only explicitly configured targets; omission means subscription."""
    if (
        not isinstance(value, dict)
        or set(value) != {"version", "targets"}
        or type(value["version"]) is not int
        or value["version"] != 1
        or not isinstance(value["targets"], dict)
    ):
        raise ValueError("expected watch policy version 1 and targets")
    result = {}
    for key, item in value["targets"].items():
        if (
            not isinstance(key, str)
            or not key
            or (sessions is not None and sessions.count(key) != 1)
        ):
            raise ValueError("unknown or ambiguous target session")
        if not isinstance(item, dict):
            raise ValueError("expected a target policy")
        mode = item.get("mode")
        if mode in ("auto", "subscribe"):
            defaults = {}
        elif mode == "wait":
            defaults = {"wait_timeout_s": 300}
        elif mode == "poll":
            defaults = {"initial_s": 2, "max_s": 30, "factor": 1.5, "stable_count": 3}
        else:
            raise ValueError("invalid watch mode")
        if set(item) - {"mode", *defaults}:
            raise ValueError("invalid options for watch mode")
        row = defaults | item
        for name in defaults:
            x = row[name]
            if name == "wait_timeout_s" and x == "infinite":
                continue
            if (
                type(x) not in (int, float)
                or not 0 < x <= 1e100
                or not math.isfinite(x)
                or name == "wait_timeout_s"
                and x > (2**63 - 1) // 1000
                or name in ("wait_timeout_s", "stable_count")
                and type(x) is not int
            ):
                raise ValueError("invalid watch timing")
        if mode == "poll" and (row["initial_s"] > row["max_s"] or row["factor"] <= 1):
            raise ValueError("invalid polling interval or factor")
        result[key] = row
    return {"version": 1, "targets": result}


def load_policy(doc, file, targets):
    from logbook_cli.services.agent_observation import _input

    try:
        return policy(_input(doc, file), [t["binding"]["session_id"] for t in targets])
    except ValueError as exc:
        raise LbError(str(exc), EXIT_USAGE) from exc


def collectors(holder, targets):
    sessions = [t["binding"]["session_id"] for t in targets]
    config = holder.get("watch_policy", {"version": 1, "targets": {}})
    policies = policy(config, sessions)["targets"]
    result = [
        Collector(t["binding"], policies.get(session, {"mode": "subscribe"}))
        for t, session in zip(targets, sessions, strict=True)
    ]
    if "watch_modes" in holder:
        for collector, mode in zip(result, holder["watch_modes"], strict=True):
            collector.pin(mode)
    elif "watch_policy" in holder and holder["state"] == "ready":
        raise ValueError("missing selected watch modes")
    return result


class Collector:
    def __init__(self, binding, options):
        self.binding = binding
        self.options = options
        self.mode = options["mode"]
        self.interval = options.get("initial_s")
        self.wait_calls = self.stable = self.queries = self.renewals = 0
        self.failed = False

    def advance(self, changed):
        if changed:
            self.interval = self.options["initial_s"]
            self.stable = 0
        else:
            self.stable += 1
            if self.stable >= self.options["stable_count"]:
                self.interval = min(
                    self.options["max_s"], self.interval * self.options["factor"]
                )
                self.stable = 0

    def describe(self):
        return dict(
            mode=self.mode,
            interval_s=self.interval,
            queries=self.queries,
            wait_timeout_s=self.options.get("wait_timeout_s"),
            wait_calls=self.wait_calls,
            renewals=self.renewals,
            failed=self.failed,
        )

    def pin(self, mode):
        if self.mode == "auto" and mode in ("subscribe", "wait"):
            self.mode = mode
            self.options = {"mode": mode}
            if mode == "wait":
                self.options["wait_timeout_s"] = 300
        elif self.mode != mode:
            raise ValueError("invalid persisted watch mode")

    async def wait(self, state, *, probe=False):
        # Matching the current state returns immediately. Wait for an edge.
        args = ["agent", "wait", self.binding["pane_id"]]
        states = [
            s for s in ("idle", "done", "working", "blocked", "unknown") if s != state
        ]
        for other in states:
            args.extend(["--until", other])
        timeout = self.options["wait_timeout_s"]
        started = time.monotonic()
        deadline = math.inf
        if probe:
            args.extend(["--timeout", "1"])
            deadline = started + 4
        elif timeout != "infinite":
            args.extend(["--timeout", str(timeout * 1000)])
            deadline = started + timeout + 4
        if not probe:
            self.wait_calls += 1
        response = await herdr.invoke_bounded(
            "local",
            *args,
            server=self.binding["server"],
            deadline=deadline,
            output_limit=256 * 1024,
        )
        if response.get("wait_timeout"):
            if probe:
                return
            if timeout == "infinite" or time.monotonic() - started < timeout * 0.9:
                raise ValueError("premature wait timeout")
            self.renewals += 1
            return False
        if response["result"]["agent"]["agent_status"] not in states:
            raise ValueError("wait did not advance")
        return True

    async def next_sample(self, previous, sample):
        if self.mode == "poll":
            await asyncio.sleep(self.interval)
        else:
            started = time.monotonic()
            if not await self.wait(previous["state"]):
                return previous, False
        self.queries += 1
        observed = await sample()
        changed = any(
            previous.get(k) != observed.get(k)
            for k in ("state", "terminal_id", "state_change_seq", "completion_seq")
        )
        if self.mode == "poll":
            self.advance(changed)
        elif not changed and time.monotonic() - started < 1:
            await asyncio.sleep(1)
        return observed, changed
