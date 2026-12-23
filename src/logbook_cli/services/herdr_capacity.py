"""Live Herdr seat inventory and durable allocation admission."""

import fcntl
import hashlib
import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path

from logbook_cli import configuration, records, storage
from logbook_cli.adapters import herdr
from logbook_cli.document import EXIT_REFUSED, EXIT_USAGE, LbError, root_path
from logbook_cli.services.common import Result


def policy(root):
    path = root / configuration.NAME
    if not path.exists() and not path.is_symlink():
        return None
    return configuration.execution_seats(configuration.read(root)[2]["settings"])


def resolve(selector, profiles, server=None):
    if selector == "local":
        status = herdr.invoke("local", "status", "--json", server=server)
        actual = status.get("server")
        name = (
            (actual.get("session") or "default") if isinstance(actual, dict) else None
        )
        if not isinstance(name, str):
            configuration.refuse("Local Herdr server identity unavailable")
        return herdr.scope_machine(selector, server or name, status), name
    profile = herdr.machine_profile(selector, profiles)
    name = profile.get("session")
    if not isinstance(name, str) or not name:
        configuration.refuse("remote machine requires an explicit Herdr server")
    machine = herdr.scope_machine(selector, server or name, profiles)
    target = profile.get("target")
    if target and any(
        entry.get("enabled") is True
        and entry.get("id") != machine
        and entry.get("target") == target
        for entry in profiles
    ):
        configuration.refuse(
            "ambiguous machine target; use one enabled profile per machine"
        )
    return machine, name


def machine_profiles():
    profiles = herdr.invoke("local", "machine", "list", "--json")
    if not isinstance(profiles, list) or any(
        not isinstance(item, dict)
        or not isinstance(item.get("id"), str)
        or not item["id"]
        or item["id"] == "local"
        for item in profiles
    ):
        configuration.refuse("Herdr machine profiles unavailable")
    return profiles


def overrides(config, profiles):
    result = {}
    for selector, limit in (config or {}).get("machines", {}).items():
        machine = "local" if selector == "local" else resolve(selector, profiles)[0]
        if machine in result:
            configuration.refuse(
                "multiple execution seat limits resolve to one machine"
            )
        result[machine] = limit
    return result


def selected(config, selector, server=None):
    needs_profiles = selector != "local" or any(
        key != "local" for key in (config or {}).get("machines", {})
    )
    profiles = machine_profiles() if needs_profiles else []
    machine, server = resolve(selector, profiles, server)
    limit = overrides(config, profiles).get(machine, (config or {}).get("default"))
    return machine, server, limit


def servers_for(machine, server):
    if machine != "local":
        return [server]
    response = herdr.invoke("local", "session", "list", "--json").get("sessions")
    if not isinstance(response, list) or any(
        not isinstance(item, dict)
        or not isinstance(item.get("name"), str)
        or not item["name"]
        or not isinstance(item.get("running"), bool)
        for item in response
    ):
        configuration.refuse("Local Herdr session inventory unavailable")
    # The caller's current server can use a socket outside the named-session registry.
    return sorted({server} | {item["name"] for item in response if item["running"]})


def inventory(machine, server):
    return {
        name: server_inventory(machine, name) for name in servers_for(machine, server)
    }


def server_inventory(machine, server):
    response = herdr.invoke(machine, "pane", "list", server=server)
    result = response.get("result")
    panes = result.get("panes") if isinstance(result, dict) else None
    if not isinstance(panes, list):
        configuration.refuse("Herdr pane inventory unavailable")
    live = {}
    for pane in panes:
        if not isinstance(pane, dict) or not valid_pane(pane.get("pane_id")):
            configuration.refuse("Herdr pane inventory has incomplete identity")
        key = pane["pane_id"]
        if key in live:
            configuration.refuse("Herdr pane inventory has duplicate identity")
        live[key] = pane
    return live


def valid_pane(pane):
    return isinstance(pane, str) and bool(pane.strip())


def snapshot(live, reservations):
    occupied = {
        (server, pane_id)
        for server, panes in live.items()
        for pane_id, pane in panes.items()
        if pane.get("agent") not in (None, "", "unknown")
        or pane.get("agent_status") not in (None, "", "unknown")
    }
    retained = {}
    unresolved = []
    for operation, entry in reservations.items():
        server, pane = entry["server"], entry["pane"]
        if pane is None or server not in live:
            retained[operation] = entry
            unresolved.append(operation)
        elif pane in live[server]:
            seen = live[server][pane].get("terminal_id")
            if not entry.get("terminal") or not seen or entry["terminal"] == seen:
                retained[operation] = entry
                occupied.add((server, pane))
                if entry.get("starting"):
                    unresolved.append(operation)
    return occupied, retained, sorted(unresolved)


def state_directory():
    return Path.home() / ".local" / "state" / "lbkit" / "herdr-capacity"


@contextmanager
def journal(machine, *, write=False, nonblocking=False):
    directory = state_directory()
    identity = hashlib.sha256(machine.encode()).hexdigest()
    path = directory / f"{identity}.json"
    fd = None
    try:
        if write:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = directory / f"{identity}.lock"
        if write or lock.exists():
            flags = os.O_RDWR | os.O_CREAT if write else os.O_RDONLY
            fd = os.open(lock, flags | os.O_NOFOLLOW, 0o600)
            mode = fcntl.LOCK_EX if write else fcntl.LOCK_SH
            fcntl.flock(fd, mode | fcntl.LOCK_NB if nonblocking else mode)
        raw = path.read_bytes() if path.exists() else None
        entries = json.loads(raw) if raw is not None else {}
        if not isinstance(entries, dict) or any(
            not isinstance(entry, dict)
            or not isinstance(entry.get("server"), str)
            or "pane" not in entry
            or (entry["pane"] is not None and not valid_pane(entry["pane"]))
            for entry in entries.values()
        ):
            raise ValueError("invalid capacity journal")

        def save(value):
            nonlocal raw
            data = json.dumps(value, sort_keys=True).encode()
            try:
                storage._replace(path, data, raw)
            except OSError as exc:
                raise LbError(
                    "Herdr capacity journal could not be saved", EXIT_REFUSED
                ) from exc
            raw = data
    except (OSError, ValueError) as exc:
        if fd is not None:
            os.close(fd)
        raise LbError("Herdr capacity journal unavailable", EXIT_REFUSED) from exc
    try:
        yield entries, save
    finally:
        if fd is not None:
            os.close(fd)


@contextmanager
def allocate(root, selector, server=None):
    # Resolve under the shared lock again so edits while waiting cannot admit stale work.
    configured = policy(root)
    machine, _, _ = selected(configured, selector, server)
    with journal(machine, write=True) as (entries, save):
        machine_now, actual, limit = selected(policy(root), selector, server)
        if machine_now != machine:
            configuration.refuse("Herdr machine changed before capacity admission")
        live = inventory(machine, actual)
        previous_panes = set(live[actual])
        occupied, retained, unresolved = snapshot(live, entries)
        if unresolved:
            configuration.refuse(
                "Herdr capacity delivery unresolved: " + ", ".join(unresolved)
            )
        if limit is not None and len(occupied) >= limit:
            configuration.refuse(
                f"Herdr capacity exhausted for {machine}: active={len(occupied)} limit={limit} remaining=0"
            )
        operation = uuid.uuid4().hex
        retained[operation] = {"server": actual, "pane": None}
        save(retained)

        def bind(pane, terminal=None, *, starting=False):
            if not valid_pane(pane) or pane in previous_panes:
                configuration.refuse(
                    "Herdr allocation identity unavailable; reconcile " + operation
                )
            try:
                observed = server_inventory(machine, actual).get(pane)
                if observed is None or (
                    terminal and observed.get("terminal_id") not in (None, terminal)
                ):
                    configuration.refuse(
                        "Herdr allocation is not visible in the selected server"
                    )
                retained[operation].update(
                    pane=pane,
                    terminal=observed.get("terminal_id") or terminal,
                    starting=starting,
                )
                save(retained)
            except LbError as exc:
                raise LbError(
                    f"{exc.message}; reconcile {operation}", EXIT_REFUSED
                ) from exc

        yield machine, actual, operation, bind


def check_reuse(root, binding):
    """Guarded transport retains the live identity check for an existing seat."""
    config = policy(root)
    if config is not None:
        machine, server, _ = selected(config, binding["machine"], binding.get("server"))
        if binding["pane_id"] not in server_inventory(machine, server):
            configuration.refuse("Herdr execution seat disappeared before reuse")


def report(root, machine=None):
    config = policy(root_path(root))
    profiles = (
        machine_profiles()
        if machine != "local"
        or any(key != "local" for key in (config or {}).get("machines", {}))
        else []
    )
    by_machine = overrides(config, profiles)
    selectors = (
        [machine]
        if machine is not None
        else [
            "local",
            *dict.fromkeys(
                profile.get("id")
                for profile in profiles
                if profile.get("enabled") is True
            ),
        ]
    )
    if machine not in (None, "local"):
        machine = resolve(machine, profiles)[0]
        selectors = [machine]
    rows = []
    for selector in selectors:
        identity, server = selector, None
        limit = by_machine.get(identity, (config or {}).get("default"))
        try:
            identity, server = resolve(selector, profiles)
            with journal(identity) as (entries, _):
                live = inventory(identity, server)
                occupied, _, unresolved = snapshot(live, entries)
            rows.append(
                {
                    "machine": identity,
                    "servers": list(live),
                    "active": len(occupied),
                    "limit": limit,
                    "remaining": None
                    if limit is None
                    else max(0, limit - len(occupied)),
                    "unresolved": unresolved,
                }
            )
        except LbError as exc:
            rows.append(
                {
                    "machine": identity,
                    "servers": [server] if server else [],
                    "active": None,
                    "limit": limit,
                    "remaining": None,
                    "unresolved": None,
                    "reason": exc.message,
                }
            )
    return Result(
        {"machines": rows},
        code=EXIT_REFUSED if any(row["active"] is None for row in rows) else 0,
    )


def reconcile(root, machine, operation, pane, not_created, released, decision):
    records.single_line(decision, "decision")
    if sum((bool(pane), not_created, released)) != 1:
        raise LbError(
            "supply exactly one of --pane, --not-created or --released", EXIT_USAGE
        )
    base = root_path(root)
    identity, _, _ = selected(policy(base), machine)
    with journal(identity, write=True) as (entries, save):
        current, server, _ = selected(policy(base), machine)
        if current != identity:
            configuration.refuse("Herdr machine changed before capacity reconciliation")
        entry = entries.get(operation)
        if entry is None:
            configuration.refuse("unknown Herdr allocation operation")
        if pane:
            if entry["pane"] not in (None, pane):
                configuration.refuse("allocation is already bound to another pane")
            live = inventory(identity, server)
            observed = live.get(entry["server"], {}).get(pane)
            if observed is None:
                configuration.refuse(
                    "reconciled pane cannot be verified in the recorded server"
                )
            entry.update(
                pane=pane, terminal=observed.get("terminal_id"), decision=decision
            )
            entry.pop("starting", None)
        else:
            if not_created and entry["pane"] is not None:
                configuration.refuse("known pane must be verified released")
            if released:
                live = inventory(identity, server)
                occupied, _, _ = snapshot(live, {operation: entry})
                if (
                    entry["pane"] is None
                    or (entry["server"], entry["pane"]) in occupied
                ):
                    configuration.refuse("known allocation can still occupy a seat")
            del entries[operation]
        save(entries)
    return {
        "operation": operation,
        "machine": identity,
        "pane": pane,
        "decision": decision,
    }


def schedule_capacity(root, targets, in_flight, *, live):
    """One read per resolved machine, including negative results. Never allocate."""
    if not live or not targets:
        return {}
    config = policy(root)
    profiles = []
    limits = {}
    try:
        if any(machine != "local" for machine, _ in targets) or any(
            name != "local" for name in (config or {}).get("machines", {})
        ):
            profiles = machine_profiles()
        limits = overrides(config, profiles)
    except LbError:
        return {}
    resolved = {}
    results = {}
    for selector, server in sorted(targets):
        try:
            identity, actual = resolve(selector, profiles, server or None)
            resolved[selector, server] = identity, actual
        except (LbError, OSError, ValueError, AttributeError):
            continue
    # Resolve occupied aliases from the same profile snapshot without probing
    # a machine merely because it holds an in-flight Task.
    holders = dict(resolved)
    for selector, server, _ in in_flight:
        if selector == "local":
            holders[selector, server] = ("local", server)
        elif profiles and (selector, server) not in holders:
            try:
                holders[selector, server] = resolve(selector, profiles, server)
            except LbError:
                return {}
    machines = {}
    for identity, server in resolved.values():
        if identity not in machines:
            machines[identity] = None
            try:
                live_panes = inventory(identity, server)
                with journal(identity, nonblocking=True) as (entries, _):
                    occupied, _, unresolved = snapshot(live_panes, entries)
                for selector, name, pane in in_flight:
                    mapped = holders.get((selector, name))
                    if mapped and mapped[0] == identity:
                        occupied.add((name, pane))
                limit = limits.get(identity, (config or {}).get("default"))
                machines[identity] = {
                    "machine": identity,
                    "servers": sorted(live_panes),
                    "limit": limit,
                    "active": len(occupied),
                    "unresolved": unresolved,
                    "remaining": None
                    if unresolved or limit is None
                    else max(0, limit - len(occupied)),
                    "occupied": occupied,
                }
            except (LbError, OSError, ValueError, AttributeError):
                pass
    for target, (identity, server) in holders.items():
        record = machines.get(identity)
        if record and server in record["servers"]:
            results[target] = record
    return results
