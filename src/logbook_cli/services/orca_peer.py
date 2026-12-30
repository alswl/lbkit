"""Kernel-backed local process anchor for Orca's application challenge."""

import ctypes
import os
import re
import subprocess
import sys
from pathlib import Path

from logbook_cli.document import EXIT_REFUSED, LbError


class BSDInfo(ctypes.Structure):
    """Darwin sys/proc_info.h proc_bsdinfo."""

    _fields_ = (
        [(name, ctypes.c_uint32) for name in (
            "flags", "status", "xstatus", "pid", "parent", "uid", "gid", "ruid",
            "rgid", "svuid", "svgid", "reserved",
        )]
        + [("comm", ctypes.c_char * 16), ("name", ctypes.c_char * 32)]
        + [(name, ctypes.c_uint32) for name in ("nfiles", "pgid", "pjobc", "tty", "tpgid")]
        + [("nice", ctypes.c_int32), ("seconds", ctypes.c_uint64), ("microseconds", ctypes.c_uint64)]
    )


def read_process(pid):
    if sys.platform != "darwin":
        raise LbError("Orca process anchoring requires Darwin proc_pidinfo", EXIT_REFUSED)
    libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    lookup = libproc.proc_pidinfo
    lookup.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    lookup.restype = ctypes.c_int
    info = BSDInfo()
    size = ctypes.sizeof(info)
    if lookup(pid, 3, 0, ctypes.byref(info), size) != size or info.pid != pid or not info.seconds:
        raise LbError("Orca process identity is unavailable", EXIT_REFUSED)
    return info


def ancestry(caller=None):
    """Walk kernel parent links, refusing an account change or recycled parent."""
    cursor = read_process(os.getpid() if caller is None else caller)
    if cursor.uid != os.geteuid():
        raise LbError("Orca calling process belongs to another account", EXIT_REFUSED)
    visited = {cursor.pid}
    while cursor.parent > 1 and cursor.parent not in visited:
        parent = read_process(cursor.parent)
        if parent.uid != os.geteuid():
            return
        if (parent.seconds, parent.microseconds) > (cursor.seconds, cursor.microseconds):
            raise LbError("Orca process ancestry changed during inspection", EXIT_REFUSED)
        visited.add(parent.pid)
        yield parent
        cursor = parent


def auto_anchor(native_agent, *, caller=None):
    """Stop at the nearest proven provider ancestor, before system parents."""
    native = native_agent.lower().encode()
    for process in ancestry() if caller is None else ancestry(caller):
        names = {process.comm.lower(), process.name.lower()}
        if native in names or any(
            name in names for name in (
                native + b"-aarch64-apple-darwin", native + b"-x86_64-apple-darwin",
            )
        ):
            return process.pid
    raise LbError(
        "Orca agent ancestor is unavailable; use --anchor-pid for the persistent "
        "agent process in the caller's ancestry", EXIT_REFUSED,
    )


def process_anchor(pid, caller=None):
    """Pin an ancestor by its own kernel birth timestamp, session and terminal."""
    if type(pid) is not int or pid <= 1 or pid == (os.getpid() if caller is None else caller):
        raise LbError("Orca anchor must be a persistent caller ancestor", EXIT_REFUSED)
    try:
        candidate = next((process for process in (ancestry() if caller is None else ancestry(caller)) if process.pid == pid), None)
        if candidate is None:
            raise LbError("Orca anchor is outside caller ancestry", EXIT_REFUSED)
        session = os.getsid(pid)
        newest = read_process(pid)
        if (
            (newest.seconds, newest.microseconds) != (candidate.seconds, candidate.microseconds)
            or newest.uid != candidate.uid or newest.tty != candidate.tty
        ):
            raise LbError("Orca process anchor was replaced", EXIT_REFUSED)
    except OSError as exc:
        raise LbError("Orca process anchor disappeared", EXIT_REFUSED) from exc
    return {
        "pid": pid, "session": session, "uid": candidate.uid, "tty": candidate.tty,
        "birth": [candidate.seconds, candidate.microseconds],
    }


def anchor(pid, binding):
    verified = process_anchor(pid)
    recipient = binding["runtime_locator"]["recipient"]
    ambient = os.environ.get("ORCA_TERMINAL_HANDLE")
    if recipient["kind"] == "terminal" and ambient and ambient != recipient["address"]:
        raise LbError("Orca terminal context does not match the binding", EXIT_REFUSED)
    if os.path.realpath(os.getcwd()) != binding["work_context"]["working_directory"]:
        raise LbError("Orca caller directory does not match the binding", EXIT_REFUSED)
    return verified


def require_anchor(stored, binding):
    if anchor(stored["pid"], binding) != stored:
        raise LbError("Orca process anchor changed after preparation", EXIT_REFUSED)
    return binding["session_id"]


def live_anchor(stored):
    try:
        pid = stored["pid"]
        info = read_process(pid)
        return (
            os.getsid(pid) == stored["session"]
            and info.uid == stored["uid"]
            and info.tty == stored["tty"]
            and [info.seconds, info.microseconds] == stored["birth"]
        )
    except (LbError, OSError):
        return False


def process_executable(pid):
    if sys.platform != "darwin":
        raise LbError("Native process executable requires Darwin proc_pidpath", EXIT_REFUSED)
    libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    lookup = libproc.proc_pidpath
    lookup.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    lookup.restype = ctypes.c_int
    result = ctypes.create_string_buffer(4096)
    if lookup(pid, result, len(result)) <= 0 or not result.value:
        raise LbError("Native process executable unavailable", EXIT_REFUSED)
    return os.path.realpath(os.fsdecode(result.value))


def process_directory(peer):
    """Read the pinned local process cwd, independently of the tool's cwd."""
    try:
        if sys.platform == "darwin" and live_anchor(peer):
            result = subprocess.run(
                ["/usr/sbin/lsof", "-a", "-p", str(peer["pid"]), "-d", "cwd", "-Fn"],
                text=True, capture_output=True, check=True, timeout=4,
            )
            fields = result.stdout.splitlines()
            if fields[:2] == [f"p{peer['pid']}", "fcwd"] and len(fields) == 3 and fields[2].startswith("n/"):
                directory = Path(fields[2][1:]).resolve(strict=True)
                if directory.is_dir() and live_anchor(peer):
                    return directory
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    raise LbError("original native process working directory is unavailable", EXIT_REFUSED)


def open_codex_journal(peer, session_hint=None):
    """Find the exact writable rollout held by the pinned Codex process."""
    if not live_anchor(peer):
        raise LbError("original Codex process is unavailable", EXIT_REFUSED)
    try:
        result = subprocess.run(
            ["/usr/sbin/lsof", "-a", "-p", str(peer["pid"]), "-Ffan"],
            text=True, capture_output=True, check=True, timeout=4,
        )
        lines = result.stdout.splitlines()
        if not lines or lines[0] != f"p{peer['pid']}":
            raise ValueError("process changed")
        journals = {}
        access = ""
        for line in lines[1:]:
            if line.startswith("f"):
                access = ""
            elif line.startswith("a"):
                access = line[1:]
            elif line.startswith("n/") and access in {"w", "u"}:
                path = Path(line[1:])
                match = re.fullmatch(r"rollout-.*-([0-9a-f-]{36})\.jsonl", path.name)
                if match and (session_hint is None or match[1] == session_hint):
                    journals[path] = match[1]
        if len(journals) == 1 and live_anchor(peer):
            return next(iter(journals.items()))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    raise LbError("original Codex writable journal is not uniquely attributable", EXIT_REFUSED)


def require_desktop_provider(peer, cli_path):
    """Require the Codex caller to descend from the desktop hosting the pinned CLI."""
    cli = Path(cli_path)
    bundle = next((part for part in cli.parents if part.suffix == ".app"), None)
    if bundle is not None and live_anchor(peer):
        contents = bundle / "Contents"
        for process in ancestry(peer["pid"]):
            program = Path(process_executable(process.pid))
            if program.is_relative_to(contents) and program != cli and live_anchor(peer):
                return
    raise LbError("Codex process is not anchored to the enrolled Orca Desktop host", EXIT_REFUSED)
