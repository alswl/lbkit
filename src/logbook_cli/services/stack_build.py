"""Render and publish the two generated Stacks outputs."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator
from uuid import uuid4

from logbook_cli.services.stacks import (
    BEGIN,
    END,
    INDEX,
    README,
    Diagnostic,
    Snapshot,
    Sources,
    conflict,
    signature,
)


def render(sources: Sources) -> dict[str, bytes]:
    lines = ["| Card | Score | Ready |", "| --- | --- | --- |"]
    for card in sources.cards:
        identity = card["id"]
        ready = "yes" if card["ready"] else "no"
        lines.append(f"| [{identity}](cards/{identity}.md) | {card['score']} | {ready} |")
    region = ("\n".join(lines) + "\n").encode()
    data = sources.readme.data
    if data is None:
        data = b"# Stacks\n\n" + BEGIN + b"\n" + region + END + b"\n"
    elif sources.readme.region is None:
        if data and not data.endswith(b"\n"):
            data += b"\n"
        data += b"\n" + BEGIN + b"\n" + region + END + b"\n"
    else:
        start, end = sources.readme.region
        data = data[:start] + region + data[end:]
    index = json.dumps({"schema_version": 1, "cards": sources.cards},
                       ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    return {README: data, INDEX: index.encode()}


def stale_outputs(snapshot: Snapshot, outputs: dict[str, bytes]) -> list[str]:
    return [path for path, expected in outputs.items()
            if snapshot.read(path, writable=True) != expected]


def stale_diagnostics(stale: list[str]) -> list[Diagnostic]:
    return [Diagnostic("GENERATED_STALE", "Run lb stack build.", path) for path in stale]


@contextmanager
def writer(snapshot: Snapshot) -> Iterator[int]:
    with snapshot.directory("stacks") as fd:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                raise conflict("stacks", "A Stacks build is already in progress.") from None
            raise
        yield fd


@dataclass(frozen=True)
class Staged:
    name: str
    device: int
    inode: int


def publish(snapshot: Snapshot, directory_fd: int, outputs: dict[str, bytes],
            stale: list[str], updated: list[str]) -> None:
    staged: dict[str, Staged] = {}
    try:
        for path in stale:
            before = snapshot.info(path)
            mode = stat.S_IMODE(before.st_mode) if before is not None else 0o666
            name = f".lb-stack-tmp-{uuid4().hex}"
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         mode, dir_fd=directory_fd)
            with os.fdopen(fd, "wb") as stream:
                temp = os.fstat(stream.fileno())
                staged[path] = Staged(name, temp.st_dev, temp.st_ino)
                stream.write(outputs[path])
                stream.flush()
                if before is not None:
                    os.fchmod(stream.fileno(), mode)
                os.fsync(stream.fileno())

        for path, stage in staged.items():
            snapshot.recheck()
            verify_stage(directory_fd, stage, path, outputs[path])
            target = path.rsplit("/", 1)[-1]
            os.replace(stage.name, target, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
            updated.append(path)
            published = os.stat(target, dir_fd=directory_fd, follow_symlinks=False)
            if (published.st_dev, published.st_ino) != (stage.device, stage.inode):
                raise conflict(path)
            snapshot.paths[path] = signature(published)
            snapshot.contents[path] = outputs[path]
            os.fsync(directory_fd)
        snapshot.recheck()
    finally:
        for stage in staged.values():
            try:
                info = os.stat(stage.name, dir_fd=directory_fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if (info.st_dev, info.st_ino) == (stage.device, stage.inode):
                os.unlink(stage.name, dir_fd=directory_fd)


def verify_stage(directory_fd: int, stage: Staged, path: str, expected: bytes) -> None:
    try:
        info = os.stat(stage.name, dir_fd=directory_fd, follow_symlinks=False)
    except FileNotFoundError:
        raise conflict(path, "Staged output disappeared.") from None
    if (info.st_dev, info.st_ino) != (stage.device, stage.inode):
        raise conflict(path, "Staged output changed identity.")

    if info.st_nlink != 1 or not stat.S_ISREG(info.st_mode):
        raise conflict(path)
    fd = os.open(stage.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        if signature(os.fstat(fd)) != signature(info) or stream.read() != expected:
            raise conflict(path, "Staged content changed.")
