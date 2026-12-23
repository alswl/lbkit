"""Kernel-backed local process anchor for Orca's application challenge."""

import ctypes
import os
import sys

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


def anchor(pid, binding):
    """Pin a same-session ancestor by its kernel birth timestamp and tty."""
    caller = os.getpid()
    if type(pid) is not int or pid <= 1 or pid == caller:
        raise LbError("Orca anchor must be a persistent caller ancestor", EXIT_REFUSED)
    try:
        session = os.getsid(caller)
        if os.getsid(pid) != session:
            raise LbError("Orca anchor is outside the caller's process session", EXIT_REFUSED)
        local = read_process(caller)
        candidate = read_process(pid)
        if (
            candidate.uid != os.geteuid() or local.uid != candidate.uid
            or candidate.tty != local.tty
        ):
            raise LbError("Orca anchor account or terminal differs from caller", EXIT_REFUSED)
        cursor = local
        visited = set()
        while cursor.pid != pid:
            if cursor.parent <= 1 or cursor.parent in visited:
                raise LbError("Orca anchor is outside caller ancestry", EXIT_REFUSED)
            visited.add(cursor.parent)
            newest = read_process(cursor.parent)
            if (newest.seconds, newest.microseconds) > (cursor.seconds, cursor.microseconds):
                raise LbError("Orca process ancestry changed during inspection", EXIT_REFUSED)
            cursor = newest
        if (cursor.seconds, cursor.microseconds) != (candidate.seconds, candidate.microseconds):
            raise LbError("Orca process anchor was replaced", EXIT_REFUSED)
        recipient = binding["runtime_locator"]["recipient"]
        if recipient["kind"] == "terminal" and (
            candidate.tty == 0xffffffff
            or os.environ.get("ORCA_TERMINAL_HANDLE") != recipient["address"]
        ):
            raise LbError("Orca terminal context does not match the binding", EXIT_REFUSED)
        if os.path.realpath(os.getcwd()) != binding["work_context"]["working_directory"]:
            raise LbError("Orca caller directory does not match the binding", EXIT_REFUSED)
    except OSError as exc:
        raise LbError("Orca process anchor disappeared", EXIT_REFUSED) from exc
    return {
        "pid": pid, "session": session, "uid": candidate.uid, "tty": candidate.tty,
        "birth": [candidate.seconds, candidate.microseconds],
    }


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
