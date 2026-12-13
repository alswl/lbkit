"""Attributable create-only publication across a lost acknowledgement."""

import hashlib
import json
import os
import stat
from pathlib import Path

from logbook_cli import state
from logbook_cli.document import EXIT_REFUSED, LbError
from logbook_cli.storage import replace_bytes_at


def private_store(base, directory):
    if not directory:
        raise LbError("pair publication requires --recovery-dir", EXIT_REFUSED)
    path = base / directory
    if not path.is_relative_to(base) or path.resolve() != path or not path.is_dir():
        raise LbError(
            "prepare a physical private recovery directory inside the root",
            EXIT_REFUSED,
        )
    info = path.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise LbError("recovery directory must be owner-private", EXIT_REFUSED)
    return path


def key(base, target):
    return hashlib.sha256(str(target.relative_to(base)).encode()).hexdigest()


def file_identity(info):
    return {"device": info.st_dev, "inode": info.st_ino}


def publish(base, target, data, store, manifest, receipt, *, revalidate=None):
    """Stage privately; a surviving hard link proves this operation won creation."""
    import fcntl

    identity = key(base, target)
    pending, stage, done = [identity + ext for ext in (".intent", ".stage", ".json")]
    if store == target.parent or store in target.parents:
        raise LbError("target must be outside recovery storage", EXIT_REFUSED)
    with (
        state.open_directory(base, store) as recovery,
        state.open_directory(base, target.parent) as destination,
    ):
        fcntl.flock(recovery, fcntl.LOCK_EX)
        if os.fstat(recovery).st_dev != os.fstat(destination).st_dev:
            raise LbError(
                "recovery storage must share the destination filesystem", EXIT_REFUSED
            )
        if revalidate:
            revalidate()
        original = json.dumps(manifest, sort_keys=True).encode()
        if (store / pending).exists():
            if (store / pending).read_bytes() != original:
                raise LbError(
                    "conflicting original intent for destination", EXIT_REFUSED
                )
        else:
            replace_bytes_at(recovery, pending, original, None)
        if (store / done).exists():
            saved = state.decode_json((store / done).read_bytes())
            if state.read_regular(base, target) != data:
                raise LbError(
                    "completed destination diverged; preserve it and resume",
                    EXIT_REFUSED,
                )
            if saved != {
                **receipt,
                "publication_identity": file_identity(target.stat()),
            }:
                raise LbError("completed publication receipt conflict", EXIT_REFUSED)
            if (store / stage).exists():
                os.unlink(stage, dir_fd=recovery)
            return saved
        if not (store / stage).exists():
            replace_bytes_at(recovery, stage, data, None)
        if (store / stage).read_bytes() != data:
            raise LbError(
                "staged candidate changed; inspect partial publication", EXIT_REFUSED
            )
        if revalidate:
            revalidate()
        try:
            os.link(
                stage,
                target.name,
                src_dir_fd=recovery,
                dst_dir_fd=destination,
                follow_symlinks=False,
            )
        except FileExistsError:
            existing = os.stat(target.name, dir_fd=destination, follow_symlinks=False)
            staged = os.stat(stage, dir_fd=recovery, follow_symlinks=False)
            if not os.path.samestat(existing, staged):
                raise LbError(
                    "competing creation preserved; review existing destination",
                    EXIT_REFUSED,
                ) from None
        os.fsync(destination)
        with state.open_regular(base, target) as handle:
            published_identity = os.fstat(handle.fileno())
            staged_identity = os.stat(stage, dir_fd=recovery, follow_symlinks=False)
            if (
                not os.path.samestat(published_identity, staged_identity)
                or handle.read() != data
            ):
                raise LbError(
                    "published content changed; preserve it and reconcile", EXIT_REFUSED
                )
        receipt = {**receipt, "publication_identity": file_identity(published_identity)}
        replace_bytes_at(
            recovery, done, json.dumps(receipt, sort_keys=True).encode(), None
        )
        os.unlink(stage, dir_fd=recovery)
        os.fsync(recovery)
        return receipt


def receipt_path(base: Path, target: Path, store: Path) -> Path:
    return store / (key(base, target) + ".json")
