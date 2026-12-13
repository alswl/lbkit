"""Attributable create-only publication across a lost acknowledgement."""

import hashlib
import json
import os
import stat
import uuid
from pathlib import Path

from logbook_cli import state
from logbook_cli.document import EXIT_REFUSED, LbError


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


def _write_record(directory, name, data):
    """Exclusive small metadata record. An interrupted partial record fails closed."""
    fd = os.open(
        name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
        dir_fd=directory,
    )
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.fsync(directory)


def _private_link(base, store, directory, name, data, manifest, *, require_new=False):
    """Journal an empty inode before filling it, then link and retire that inode."""
    marker = name + ".owner"
    prefix = ".lb-" + name + "-"
    expected = {
        "operation": manifest,
        "target": name,
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    witness = name + ".inode"
    fresh = not os.path.lexists(store / marker)
    if fresh:
        if os.path.lexists(store / name):
            if require_new:
                raise LbError("competing state publication preserved", EXIT_REFUSED)
            # Earlier releases have no scratch attribution. Never search for it.
            if state.read_regular(base, store / name) != data:
                raise LbError("private publication content changed", EXIT_REFUSED)
            return
        temporary = prefix + uuid.uuid4().hex
        fd = os.open(
            temporary,
            os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory,
        )
        try:
            record = {
                **expected,
                "temporary": temporary,
                "identity": file_identity(os.fstat(fd)),
            }
            _write_record(
                directory, marker, json.dumps(record, sort_keys=True).encode()
            )
            os.link(
                temporary,
                witness,
                src_dir_fd=directory,
                dst_dir_fd=directory,
                follow_symlinks=False,
            )
            os.fsync(directory)
        finally:
            os.close(fd)
    else:
        try:
            record = state.decode_json(state.read_regular(base, store / marker))
            if not isinstance(record, dict) or "identity" not in record:
                raise ValueError("missing publication identity")
            temporary = record["temporary"]
            if (
                not isinstance(temporary, str)
                or not temporary.startswith(prefix)
                or uuid.UUID(hex=temporary[len(prefix) :]).hex
                != temporary[len(prefix) :]
                or any(record.get(k) != v for k, v in expected.items())
            ):
                raise ValueError("wrong publication owner")
        except (ValueError, KeyError, TypeError) as exc:
            raise LbError(
                "invalid private publication owner; reconcile before retry",
                EXIT_REFUSED,
            ) from exc

    linked = os.path.lexists(store / name)
    if linked and (
        file_identity(os.stat(name, dir_fd=directory, follow_symlinks=False))
        != record["identity"]
        or state.read_regular(base, store / name) != data
    ):
        raise LbError("private publication identity or bytes changed", EXIT_REFUSED)
    anchor = name if linked else witness
    if (
        not os.path.lexists(store / anchor)
        or file_identity(os.stat(anchor, dir_fd=directory, follow_symlinks=False))
        != record["identity"]
    ):
        raise LbError("private publication witness changed", EXIT_REFUSED)
    if os.path.lexists(store / temporary):
        fd = os.open(
            temporary, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
        )
        with os.fdopen(fd, "r+b") as stream:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or file_identity(info) != record["identity"]
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.getuid()
            ):
                raise LbError("temporary publication identity changed", EXIT_REFUSED)
            current = stream.read()
            if current != data:
                if not fresh or linked or current or info.st_nlink != 2:
                    raise LbError("temporary publication bytes changed", EXIT_REFUSED)
                stream.write(data)
                stream.flush()
            os.fsync(fd)
            if not linked:
                os.link(
                    temporary,
                    name,
                    src_dir_fd=directory,
                    dst_dir_fd=directory,
                    follow_symlinks=False,
                )
                os.fsync(directory)
            if not os.path.samestat(
                os.stat(temporary, dir_fd=directory, follow_symlinks=False), info
            ):
                raise LbError("temporary publication ownership changed", EXIT_REFUSED)
            if state.read_regular(base, store / temporary) != data:
                raise LbError("temporary publication bytes changed", EXIT_REFUSED)
            os.unlink(temporary, dir_fd=directory)
    elif not linked:
        raise LbError("reserved private publication is missing", EXIT_REFUSED)
    if os.path.lexists(store / witness):
        if (
            file_identity(os.stat(witness, dir_fd=directory, follow_symlinks=False))
            != record["identity"]
            or state.read_regular(base, store / witness) != data
        ):
            raise LbError("private publication witness changed", EXIT_REFUSED)
        os.unlink(witness, dir_fd=directory)
    os.unlink(marker, dir_fd=directory)
    os.fsync(directory)


def _reserved_identity(base, directory, name):
    marker = directory / (name + ".owner")
    try:
        record = state.decode_json(state.read_regular(base, marker))
        temporary = record["temporary"]
        prefix = ".lb-" + name + "-"
        if (
            not isinstance(temporary, str)
            or not temporary.startswith(prefix)
            or uuid.UUID(hex=temporary[len(prefix) :]).hex != temporary[len(prefix) :]
        ):
            raise ValueError("invalid temporary file attribution")
        identity = record["operation"]
        documents = identity["document_paths"]
        run_id = identity["run_id"]
        if (
            record["target"] != name
            or not isinstance(run_id, str)
            or uuid.UUID(hex=run_id).hex != run_id
            or set(identity) != {"run_id", "log_path", "document_paths"}
            or not isinstance(documents, list)
            or documents != sorted(set(documents))
            or identity["log_path"] not in documents
            or any(
                not isinstance(key, str)
                or not Path(key).parts
                or Path(key).is_absolute()
                or ".." in Path(key).parts
                or Path(key).as_posix() != key
                for key in documents
            )
        ):
            raise ValueError("invalid document ownership")
        # A marker alone cannot prove a disjoint reservation. Corroborate its
        # claimed document set with the journaled inode and payload digest.
        witness = directory / (name + ".inode")
        anchor = witness if os.path.lexists(witness) else directory / name
        with state.open_regular(base, anchor) as stream:
            payload = stream.read()
            if (
                file_identity(os.fstat(stream.fileno())) != record["identity"]
                or hashlib.sha256(payload).hexdigest() != record["sha256"]
                or state.decode_json(payload)["identity"] != identity
            ):
                raise ValueError("identity or bytes changed")
        for attributed in (directory / name, directory / temporary):
            if (
                os.path.lexists(attributed)
                and file_identity(attributed.lstat()) != record["identity"]
            ):
                raise ValueError(f"identity or bytes changed at {attributed.name}")
        if not os.path.lexists(directory / name) and not os.path.lexists(
            directory / temporary
        ):
            raise ValueError("reserved temporary is missing")
        return identity
    except (ValueError, OSError, TypeError, KeyError) as exc:
        raise LbError(
            f"invalid state publication intent {marker.name}: {exc}; "
            "preserve the files and resolve ownership before retry",
            EXIT_REFUSED,
        ) from exc


def pending_state_id(base, target, log_key, paths):
    """Under the project lock, check all current owners before admitting any init."""
    directory = target.parent
    if not directory.exists():
        return None
    requested = set(paths)
    pending = None
    names = {
        entry.name.rsplit(".", 1)[0]
        for entry in directory.iterdir()
        if entry.name.endswith((".json.owner", ".json.inode"))
    }
    for name in sorted(names):
        identity = _reserved_identity(base, directory, name)
        documents = identity["document_paths"]
        overlap = sorted(requested.intersection(documents))
        if (
            name == target.name
            and log_key == identity["log_path"]
            and paths == documents
        ):
            pending = identity["run_id"]
        elif name == target.name or overlap:
            detail = ", ".join(overlap) if overlap else "target name"
            raise LbError(
                f"pending Run {name} reserves {detail}; preserve the reservation "
                "and replay its exact authorized init-state command",
                EXIT_REFUSED,
            )
    return pending


def publish_initial_state(base, target, data, identity):
    """Caller holds the project writer lock; state updates use their existing regime."""
    with state.open_directory(base, target.parent) as directory:
        _private_link(
            base,
            target.parent,
            directory,
            target.name,
            data,
            identity,
            require_new=True,
        )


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
            _write_record(recovery, pending, original)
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
            _private_link(
                base,
                store,
                recovery,
                done,
                json.dumps(saved, sort_keys=True).encode(),
                manifest,
            )
            if os.path.lexists(store / stage):
                if (
                    file_identity(
                        os.stat(stage, dir_fd=recovery, follow_symlinks=False)
                    )
                    != saved["publication_identity"]
                ):
                    raise LbError(
                        "completed stage belongs to another file", EXIT_REFUSED
                    )
                os.unlink(stage, dir_fd=recovery)
                os.fsync(recovery)
            return saved
        _private_link(base, store, recovery, stage, data, manifest)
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
        _private_link(
            base,
            store,
            recovery,
            done,
            json.dumps(receipt, sort_keys=True).encode(),
            manifest,
        )
        os.unlink(stage, dir_fd=recovery)
        os.fsync(recovery)
        return receipt


def receipt_path(base: Path, target: Path, store: Path) -> Path:
    return store / (key(base, target) + ".json")
