"""Guarded filesystem writes with compare-and-swap and atomic replacement."""

import os
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path

from logbook_cli.document import EXIT_REFUSED, Document, LbError


class WriterBusy(LbError):
    """A cooperating writer lock refused admission before publication."""

    def __init__(self, message: str) -> None:
        super().__init__(message, EXIT_REFUSED)


@contextmanager
def legacy_document_lock(
    root: Path, project: Path, *, shared: bool = False,
    busy: str = "another document writer is active",
):
    """Lock the caller root and the project shared by equivalent --root scopes."""
    import fcntl

    from logbook_cli.state import open_directory

    mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
    with ExitStack() as locks:
        for path in dict.fromkeys((root, project)):
            fd = locks.enter_context(open_directory(root, path))
            try:
                fcntl.flock(fd, mode | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise WriterBusy(busy) from exc
        yield


def _sync_directory(path: Path) -> None:
    directory = os.open(path, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def create_bytes(path: Path, content: bytes, dry_run: bool) -> None:
    """Publish a complete new file without ever replacing an existing entry."""
    if path.exists() or path.is_symlink():
        raise LbError("create-only output already exists", EXIT_REFUSED)
    if dry_run:
        return
    fd, temporary = tempfile.mkstemp(prefix=".lb-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, path)
            _sync_directory(path.parent)
        except FileExistsError as exc:
            raise LbError(
                "create-only output appeared concurrently", EXIT_REFUSED
            ) from exc
    finally:
        os.unlink(temporary)


def _replace(path: Path, data: bytes, expected: bytes | None) -> None:
    fd, temporary = tempfile.mkstemp(prefix=".lb-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if path.exists():
            os.chmod(temporary, path.stat().st_mode)
        if (
            path.is_symlink()
            or (path.read_bytes() if path.exists() else None) != expected
        ):
            raise LbError(
                "file changed during write preparation: " + str(path), EXIT_REFUSED
            )
        if expected is None:
            # Create-only: never clobber a file that appeared after the check.
            try:
                os.link(temporary, path)
            except FileExistsError as exc:
                raise LbError(
                    "file appeared during write preparation: " + str(path),
                    EXIT_REFUSED,
                ) from exc
        else:
            os.replace(temporary, path)
        _sync_directory(path.parent)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def write_bytes(
    doc: Document, changed: bytes, dry_run: bool, *, create: bool = False
) -> None:
    """Serialize cooperating writers and journal recoverable two-file updates."""
    import base64
    import json

    from logbook_cli.state import (
        MARKDOWN_SUFFIXES,
        encode,
        encode_file,
        journal_for,
        path_for,
        project,
        read_file,
        section,
    )

    if dry_run:
        return
    state = path_for(doc.path, doc.root)
    journal = journal_for(doc.path, doc.root)
    key = section(doc.path, doc.root)
    markdown = doc.path.suffix in MARKDOWN_SUFFIXES
    scope = project(doc.path, doc.root) if markdown else doc.root
    with legacy_document_lock(doc.root, scope):
        from logbook_cli.services.workflow_pairs import guard_structural_write
        guard_structural_write(doc.root, doc.path)
        if markdown:
            from logbook_cli import unified

            if unified.locate(doc.root, doc.path)[0] is not None:
                raise LbError("document authority changed; reread before writing", EXIT_REFUSED)
        if journal.exists() or journal.is_symlink():
            raise LbError(
                "unfinished metadata transaction; use log recover", EXIT_REFUSED
            )
        if doc.path.is_symlink():
            raise LbError("document cannot be a symlink", EXIT_REFUSED)
        before = None if create else doc.data

        def stale(path):
            return LbError(
                "file changed since context; reread before writing: " + str(path),
                EXIT_REFUSED,
            )

        def verify():
            for path, expected in [(doc.path, before), *doc.dependencies]:
                if (
                    path.is_symlink()
                    or (path.read_bytes() if path.exists() else None) != expected
                ):
                    raise stale(path)
            # Other documents of the same mind may change their own sections.
            for path, expected in [(doc.path, doc.state_data), *doc.state_dependencies]:
                _, documents = read_file(path_for(path, doc.root))
                if encode(documents.get(section(path, doc.root), {})) != expected:
                    raise stale(path_for(path, doc.root))
            return read_file(state)

        state_before, documents = verify()
        state_after = state_before
        if encode(doc.metadata) != doc.state_data:
            documents = {k: v for k, v in documents.items() if k != key}
            if doc.metadata:
                documents[key] = doc.metadata
            state_after = encode_file(documents)
        changes = [
            (p, old, new)
            for p, old, new in [
                (doc.path, before, changed),
                (state, state_before, state_after),
            ]
            if old != new
        ]
        if not changes:
            return
        if state_after is not None:
            state.parent.mkdir(exist_ok=True)
        if len(changes) > 1:

            def encoded(data):
                return None if data is None else base64.b64encode(data).decode("ascii")

            payload = [
                {
                    "path": str(p.relative_to(doc.root)),
                    "before": encoded(old),
                    "after": encoded(new),
                }
                for p, old, new in changes
            ]
            create_bytes(journal, json.dumps(payload).encode(), False)
            # After this point an interrupted write is deliberately visible to readers.
            if verify()[0] != state_before:
                raise stale(state)
        for path, old, value in changes:
            if value is None:
                path.unlink()
                _sync_directory(path.parent)
            else:
                _replace(path, value, old)
        if len(changes) > 1:
            journal.unlink()
            _sync_directory(journal.parent)


def recover(root: Path, path: Path, expected: str | None, dry_run: bool) -> dict:
    """Roll forward only when every file still matches a recorded before/after image."""
    import base64
    import hashlib
    import json

    from logbook_cli.state import journal_for, path_for, project

    with legacy_document_lock(root, project(path, root)):
        from logbook_cli.services.workflow_pairs import guard_structural_write
        if not dry_run:
            guard_structural_write(root, path)
        from logbook_cli import unified

        if unified.locate(root, path)[0] is not None:
            raise LbError("legacy recovery requires legacy document authority", EXIT_REFUSED)
        journal = journal_for(path, root)
        state = path_for(path, root)
        if journal.is_symlink() or not journal.is_file():
            raise LbError("no regular recovery journal", EXIT_REFUSED)
        data = journal.read_bytes()
        try:
            rows = json.loads(data)
            if not isinstance(rows, list) or not rows or len(rows) > 2:
                raise ValueError("invalid transaction entries")
            changes = []
            seen = set()
            for row in rows:
                if set(row) != {"path", "before", "after"}:
                    raise ValueError("invalid transaction target")
                relative = Path(row["path"])
                target = root / relative
                # Only this mind's state file and its own Markdown documents.
                if (
                    relative.is_absolute()
                    or ".." in relative.parts
                    or row["path"] in seen
                    or not (
                        target == state
                        or (target.suffix == ".md" and path_for(target, root) == state)
                    )
                ):
                    raise ValueError("invalid transaction target")
                seen.add(row["path"])
                if target.is_symlink():
                    raise ValueError("symlink transaction target")
                before, after = [
                    None if row[k] is None else base64.b64decode(row[k], validate=True)
                    for k in ("before", "after")
                ]
                current = target.read_bytes() if target.exists() else None
                if current not in (before, after):
                    raise ValueError(
                        "subsequent edit prevents recovery: " + row["path"]
                    )
                changes.append((target, current, after))
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise LbError(str(exc), EXIT_REFUSED) from exc
        token = hashlib.sha256(data).hexdigest()
        if not dry_run:
            if expected != token:
                raise LbError(
                    "use log recover --dry-run and its version_token", EXIT_REFUSED
                )
            for target, current, after in changes:
                if after is None:
                    target.unlink(missing_ok=True)
                else:
                    _replace(target, after, current)
            journal.unlink()
            _sync_directory(journal.parent)
        return {
            "version_token": token,
            "dry_run": dry_run,
            "recovered": not dry_run,
            "files": [str(p.relative_to(root)) for p, _, _ in changes],
        }


def replace_bytes_at(
    directory: int, name: str, data: bytes, expected: bytes | None, *,
    mode: int = 0o600, before_replace=None, publication_check=None,
) -> None:
    """Atomic single-file CAS relative to a pinned, caller-locked directory.

    The caller owns writer exclusion. All file opens reject symlinks; replacing
    an ancestor path cannot redirect this transaction into a different directory.
    """
    import stat
    import uuid

    if directory is None or Path(name).name != name or name in {".", ".."}:
        raise LbError(
            "invalid_transition: atomic target requires a pinned directory and filename",
            EXIT_REFUSED,
        )
    temporary = ".lb-" + uuid.uuid4().hex
    fd = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode, dir_fd=directory
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            if mode != 0o600:
                os.fchmod(handle.fileno(), mode)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if publication_check is not None and before_replace is not None:
            before_replace()
        try:
            current_fd = os.open(
                name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
            )
        except FileNotFoundError:
            current = None
        else:
            with os.fdopen(current_fd, "rb") as handle:
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode) or (
                    publication_check is not None and info.st_nlink != 1
                ):
                    raise LbError("unsafe atomic file target", EXIT_REFUSED)
                current = handle.read(len(expected or b"") + 1)
        if current != expected:
            raise LbError("version_conflict: atomic file changed", EXIT_REFUSED)
        if publication_check is not None:
            publication_check()
        elif before_replace is not None:
            before_replace()
        if expected is None:
            os.link(
                temporary,
                name,
                src_dir_fd=directory,
                dst_dir_fd=directory,
                follow_symlinks=False,
            )
        else:
            os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass
