"""Read, validate and query the consumer-owned Stacks sources."""

from __future__ import annotations

import errno
import os
import posixpath
import re
import stat
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Iterator
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt
from markdown_it.token import Token
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from ruamel.yaml.nodes import MappingNode, SequenceNode

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
CLI = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]*(?: [a-zA-Z0-9][a-zA-Z0-9_-]*)*")
HOST = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")
NAMESPACED_SKILL = re.compile(rf"{SLUG.pattern}(?:/{SLUG.pattern})?")
RESOURCE_MARKER = "<!-- lb-stack:resources -->"
KINDS = ("docs", "repo", "skill", "cli")
CATALOG = "stacks/catalog.yaml"
CARDS = "stacks/cards"
README = "stacks/README.md"
INDEX = "stacks/index.json"
BEGIN = b"<!-- lb-stack:begin -->"
END = b"<!-- lb-stack:end -->"
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
PATH_CHANGED = (errno.ENOENT, errno.ENOTDIR, errno.ELOOP)


@dataclass(frozen=True)
class Diagnostic:
    code: str
    message: str
    path: str | None = None
    line: int | None = None


class StackError(Exception):
    def __init__(self, status: str, code: str, message: str,
                 path: str | None = None, line: int | None = None,
                 related: tuple[Diagnostic, ...] = ()):
        super().__init__(message)
        self.status = status
        self.diagnostic = Diagnostic(code, message, path, line)
        self.diagnostics = (self.diagnostic, *related)


def invalid(code: str, message: str, path: str, line: int | None = None) -> StackError:
    return StackError("invalid", code, message, path, line)


def conflict(path: str, message: str = "Input changed during the operation.") -> StackError:
    return StackError("conflict", "WRITE_CONFLICT", message, path)


def signature(info: os.stat_result) -> tuple[int, ...]:
    identity = (info.st_dev, info.st_ino, info.st_mode)
    if stat.S_ISDIR(info.st_mode):
        return identity
    return (*identity, info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class Snapshot:
    """Use root-relative descriptors and verify observed inputs before returning."""

    def __init__(self, root_fd: int, root: Path | None = None):
        self.root_fd = root_fd
        self.root = root
        self.root_identity = signature(os.fstat(root_fd))
        self.paths: dict[str, tuple[int, ...] | None] = {}
        self.contents: dict[str, bytes | None] = {}
        self.membership: dict[str, tuple[str, ...]] = {}

    def observe(self, path: str, info: os.stat_result | None) -> None:
        current = None if info is None else signature(info)
        if self.paths.setdefault(path, current) != current:
            raise conflict(path)
        if info is not None and stat.S_ISLNK(info.st_mode):
            raise invalid("PATH_UNSAFE", "Symbolic links are outside Stacks path rules.", path)

    @contextmanager
    def directory(self, path: str) -> Iterator[int]:
        fd = os.dup(self.root_fd)
        try:
            parts: list[str] = []
            for part in path.split("/") if path else []:
                parts.append(part)
                current = "/".join(parts)
                try:
                    info = os.stat(part, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    self.observe(current, None)
                    raise
                self.observe(current, info)
                if not stat.S_ISDIR(info.st_mode):
                    raise invalid("PATH_UNSAFE", "Expected a directory.", current)
                try:
                    child = os.open(part, DIR_FLAGS, dir_fd=fd)
                except OSError as exc:
                    if exc.errno in PATH_CHANGED:
                        raise conflict(current) from None
                    raise
                os.close(fd)
                fd = child
                self.observe(current, os.fstat(fd))
            yield fd
        finally:
            os.close(fd)

    def info(self, path: str) -> os.stat_result | None:
        if not path:
            return os.fstat(self.root_fd)
        parent, _, name = path.rpartition("/")
        try:
            with self.directory(parent) as fd:
                try:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    info = None
                self.observe(path, info)
                return info
        except FileNotFoundError:
            return None

    def read(self, path: str, *, writable: bool = False) -> bytes | None:
        info = self.info(path)
        data = None
        if info is not None:
            if not stat.S_ISREG(info.st_mode) or (writable and info.st_nlink != 1):
                raise invalid("PATH_UNSAFE", "Expected a regular file with safe ownership.", path)
            parent, _, name = path.rpartition("/")
            try:
                with self.directory(parent) as directory_fd:
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                 dir_fd=directory_fd)
            except OSError as exc:
                if exc.errno in PATH_CHANGED:
                    raise conflict(path) from None
                raise
            with os.fdopen(fd, "rb") as stream:
                self.observe(path, os.fstat(stream.fileno()))
                data = stream.read()
                self.observe(path, os.fstat(stream.fileno()))
        if self.contents.setdefault(path, data) != data:
            raise conflict(path)
        return data

    def members(self, path: str) -> tuple[str, ...]:
        try:
            with self.directory(path) as fd:
                names = tuple(sorted(name for name in os.listdir(fd) if not name.startswith(".")))
        except FileNotFoundError:
            names = ()
        if self.membership.setdefault(path, names) != names:
            raise conflict(path)
        return names

    def recheck(self) -> None:
        if self.root is not None:
            try:
                current = signature(self.root.lstat())
            except FileNotFoundError:
                raise conflict(".") from None
            if current != self.root_identity:
                raise conflict(".")
        for path in tuple(self.paths):
            self.info(path)
        for path in tuple(self.contents):
            self.read(path)
        for path in tuple(self.membership):
            self.members(path)


@dataclass(frozen=True)
class Readme:
    data: bytes | None
    region: tuple[int, int] | None


@dataclass(frozen=True)
class Sources:
    cards: list[dict[str, Any]]
    readme: Readme


class LinkParser(MarkdownIt):
    # Collect all destinations, including links CommonMark renderers suppress.
    def validateLink(self, url: str) -> bool:
        return True

    def normalizeLink(self, url: str) -> str:
        return url


@lru_cache(maxsize=1)
def markdown() -> MarkdownIt:
    return LinkParser("commonmark")


def decode(data: bytes, path: str) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise invalid("SCHEMA_INVALID", "Expected UTF-8.", path,
                      data[:exc.start].count(b"\n") + 1) from None
    if text.startswith("\ufeff"):
        raise invalid("SCHEMA_INVALID", "UTF-8 BOM is unexpected.", path, 1)
    return text


def yaml_mapping(text: str, path: str, offset: int = 0) -> dict[str, Any]:
    yaml = YAML(typ="safe", pure=True)
    yaml.version = (1, 2)
    yaml.allow_duplicate_keys = False
    try:
        for event in yaml.parse(text):
            if (getattr(event, "anchor", None) is not None
                    or getattr(event, "tag", None) is not None
                    or (getattr(event, "value", None) == "<<" and event.style is None)
                    or getattr(event, "version", None) not in (None, (1, 2))):
                raise invalid("SCHEMA_INVALID", "Unsupported YAML syntax.", path,
                              offset + event.start_mark.line + 1)
        result = yaml.load(text)
    except (YAMLError, ValueError, OverflowError, TypeError, RecursionError) as exc:
        mark = getattr(exc, "problem_mark", None)
        raise invalid("SCHEMA_INVALID", "Expected one strict YAML 1.2 mapping with unique keys.",
                      path, offset + (mark.line if mark else 0) + 1) from None
    if not isinstance(result, dict) or any(type(key) is not str for key in result):
        raise invalid("SCHEMA_INVALID", "Expected a mapping with string keys.", path, offset + 1)
    return result


def shape(value: Any, fields: str, path: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != set(fields.split()):
        raise invalid("SCHEMA_INVALID", f"Expected fields: {fields}.", path)
    return value


def slug(value: Any, path: str) -> str:
    if not isinstance(value, str) or not SLUG.fullmatch(value):
        raise invalid("SCHEMA_INVALID", "Expected a lowercase ASCII slug.", path)
    return value


def human(value: Any, path: str, line: int | None = None) -> str:
    if (not isinstance(value, str) or not value or value != value.strip()
            or any(unicodedata.category(char) in {"Cc", "Cs", "Zl", "Zp"} for char in value)):
        raise invalid("SCHEMA_INVALID", "Expected a nonblank trimmed single-line string.", path, line)
    return value


def array(value: Any, path: str) -> list[Any]:
    if not isinstance(value, list):
        raise invalid("SCHEMA_INVALID", "Expected an array.", path)
    return value


def unique(values: list[Any], path: str) -> None:
    if len(set(values)) != len(values):
        raise invalid("IDENTITY_DUPLICATE", "Duplicate identity in source.", path)


def root_path(value: Any, source: str) -> str:
    if (not isinstance(value, str) or any(char in value for char in "\\%?#")
            or any(part in ("", ".", "..") for part in value.split("/"))
            or any(unicodedata.category(char) in {"Cc", "Cs"} for char in value)):
        raise invalid("PATH_UNSAFE", "Expected a repository-relative POSIX path.", source)
    return value


def require_target(snapshot: Snapshot, target: str, source: str, *,
                   kind: str = "", line: int | None = None) -> os.stat_result:
    info = snapshot.info(target)
    if (info is None or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))
            or (kind == "file" and not stat.S_ISREG(info.st_mode))
            or (kind == "directory" and not stat.S_ISDIR(info.st_mode))):
        raise invalid("REFERENCE_INVALID", f"Missing or wrong-type target: {target}.", source, line)
    return info


def web_url(value: str) -> bool:
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value):
        return False
    if "\\" in value or re.search(r"%(?![a-fA-F0-9]{2})", value):
        return False
    try:
        url = urlsplit(value)
        host = url.hostname
        url.port  # Validate a port if present.
        return (url.scheme in ("http", "https") and host is not None and url.username is None
                and len(host.rstrip(".")) <= 253
                and all(HOST.fullmatch(label) for label in host.removesuffix(".").split(".")))
    except ValueError:
        return False


def link_target(snapshot: Snapshot, target: str, path: str, line: int) -> None:
    if target.startswith("#"):
        return
    try:
        parsed = urlsplit(target)
        local = unquote(parsed.path, errors="strict")
    except ValueError:
        raise invalid("REFERENCE_INVALID", "Malformed Markdown destination.", path, line) from None
    if parsed.scheme or parsed.netloc:
        if not web_url(target):
            raise invalid("REFERENCE_INVALID", "External links require valid HTTP(S).", path, line)
        return
    if (local.startswith("/") or "\\" in local
            or any(ord(char) < 32 or ord(char) == 127 for char in local)
            or re.search(r"%(?![a-fA-F0-9]{2})", parsed.path)):
        raise invalid("PATH_UNSAFE", "Unsafe Markdown destination.", path, line)
    if not local:
        require_target(snapshot, path, path, line=line)
        return
    local_target(snapshot, local, path, line)


def local_target(snapshot: Snapshot, local: str, path: str, line: int | None,
                 kind: str = "") -> str:
    # Check each traversed component, including the directory in a/../b.
    parts = path.split("/")[:-1]
    components = local.split("/")
    for index, part in enumerate(components):
        if part == "..":
            if not parts:
                raise invalid("PATH_UNSAFE", "Markdown link leaves the repository.", path, line)
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
            require_target(snapshot, "/".join(parts), path,
                           kind="directory" if index < len(components) - 1 else "", line=line)
    target = "/".join(parts)
    require_target(snapshot, target, path, kind=kind, line=line)
    return target


def link_children(tokens: list[Token]) -> Iterator[str]:
    for token in tokens:
        if token.type == "link_open":
            yield str(token.attrGet("href"))
        elif token.type == "image":
            yield str(token.attrGet("src"))
        if token.children:
            yield from link_children(token.children)


def validate_links(snapshot: Snapshot, text: str, path: str, offset: int = 0) -> None:
    for token in markdown().parse(text):
        if token.map is not None and token.children:
            for destination in link_children(token.children):
                link_target(snapshot, destination, path, offset + token.map[0] + 1)


def readme_source(snapshot: Snapshot, data: bytes | None) -> Readme:
    if data is None:
        return Readme(None, None)
    text = decode(data, README)
    fences = [token.map for token in markdown().parse(text) if token.type == "fence"]
    marks = []
    offset = 0
    for line_index, line in enumerate(data.splitlines(keepends=True)):
        content = line.removesuffix(b"\n").removesuffix(b"\r")
        if content in (BEGIN, END) and not any(r and r[0] <= line_index < r[1] for r in fences):
            marks.append((content, offset, offset + len(line), line_index))
        offset += len(line)
    if not marks:
        probe = text + ("" if text.endswith("\n") else "\n") + "\n" + BEGIN.decode() + "\n"
        final_line = probe.count("\n") - 1
        if any(t.type == "fence" and t.map and t.map[0] <= final_line < t.map[1]
               for t in markdown().parse(probe)):
            raise invalid("MARKER_INVALID", "Close the README code fence before building.", README)
        validate_links(snapshot, text, README)
        return Readme(data, None)
    if [mark[0] for mark in marks] != [BEGIN, END]:
        raise invalid("MARKER_INVALID", "Expected one ordered README marker pair.",
                      README, marks[0][3] + 1)
    start, end = marks[0][2], marks[1][1]
    # Keep positions and reference definitions in the manual portions intact.
    masked = data[:start] + b"\n" * data[start:end].count(b"\n") + data[end:]
    validate_links(snapshot, masked.decode("utf-8"), README)
    return Readme(data, (start, end))


def normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def score(trials: int, verified: int) -> int:
    return 2 + min(verified, 3) if verified else min(trials, 2)


@dataclass(frozen=True)
class ResourceDeclaration:
    kind: str
    label: str
    target: str
    key: tuple[str, str]
    line: int | None
    origin: str
    local_only: bool = False

    def projection(self) -> dict[str, str]:
        return {"kind": self.kind, "label": self.label, "target": self.target}


def file_uri_key(target: str, path: str, line: int | None) -> str:
    error = invalid("REFERENCE_INVALID", "Invalid local file URI.", path, line)
    if (not target.lower().startswith("file://")
            or any(c.isspace() or c in "\\?#" for c in target)
            or re.search(r"%(?![a-fA-F0-9]{2})|%2[fF]|%5[cC]", target)):
        raise error
    try:
        uri = urlsplit(target)
        decoded = unquote(uri.path, errors="strict")
    except ValueError:
        raise error from None
    if (uri.netloc.lower() not in ("", "localhost") or not decoded.startswith("/")
            or decoded.startswith("//")
            or any(unicodedata.category(c) in {"Cc", "Cs"} or c == "\\" for c in decoded)):
        raise error
    return "file://" + posixpath.normpath(decoded)


def resource_declaration(snapshot: Snapshot, value: dict[str, Any], path: str,
                         line: int | None, origin: str) -> ResourceDeclaration:
    kind, label, target = (value[name] for name in ("kind", "label", "target"))
    label = human(label, path, line)
    target = human(target, path, line)
    if kind not in KINDS:
        raise invalid("SCHEMA_INVALID", "Unknown resource kind.", path, line)
    key = target
    local_only = False
    if kind == "skill":
        if not NAMESPACED_SKILL.fullmatch(target):
            raise invalid("SCHEMA_INVALID", "Expected a Skill slug or namespace/slug.", path, line)
    elif kind == "cli":
        if not CLI.fullmatch(target):
            raise invalid("SCHEMA_INVALID", "Expected plain CLI command words.", path, line)
    elif target.lower().startswith("file:"):
        key = file_uri_key(target, path, line)
        local_only = True
    elif "://" in target or (origin == "body" and re.match(r"^[^/]*:", target)):
        if not web_url(target):
            raise invalid("REFERENCE_INVALID", "External resources require valid HTTP(S).", path, line)
        uri = urlsplit(target)
        # urlunsplit drops empty delimiters, which are significant for comparison here.
        prefix = target.index("://") + 3
        after_host = prefix + len(uri.netloc)
        key = f"{uri.scheme}://{uri.netloc.lower()}{target[after_host:]}"
    else:
        expected = "file" if kind == "docs" else "directory"
        if origin == "body":
            if (target.startswith("/") or any(c in target for c in "\\?#")
                    or re.search(r"%(?![a-fA-F0-9]{2})|%2[fF]|%5[cC]", target)):
                raise invalid("PATH_UNSAFE", "Unsafe relative resource destination.", path, line)
            try:
                decoded = unquote(target, errors="strict")
            except UnicodeError:
                raise invalid("PATH_UNSAFE", "Invalid resource path encoding.", path, line) from None
            if any(unicodedata.category(c) in {"Cc", "Cs"} for c in decoded):
                raise invalid("PATH_UNSAFE", "Unsafe character in resource path.", path, line)
            target = local_target(snapshot, decoded, path, line, expected)
        else:
            require_target(snapshot, root_path(target, path), path, kind=expected)
        key = target
    domain = "address" if kind in ("docs", "repo") else kind
    return ResourceDeclaration(kind, label, target, (domain, key), line, origin, local_only)


def body_resource_fields(item: list[Token], path: str, line: int) -> dict[str, str]:
    error = invalid("SCHEMA_INVALID", "Malformed Markdown resource list item.", path, line)
    if [token.type for token in item] != ["paragraph_open", "inline", "paragraph_close"]:
        raise error
    inline = item[1]
    if not inline.map or inline.map[1] - inline.map[0] != 1:
        raise error
    children = inline.children or []
    types = [token.type for token in children]
    if types == ["text", "link_open", "text", "link_close"]:
        kind = children[0].content.removesuffix(": ")
        if kind in ("docs", "repo") and children[0].content == kind + ": ":
            if set(children[1].attrs) == {"href"}:
                return {"kind": kind, "label": children[2].content,
                        "target": str(children[1].attrGet("href"))}
    elif types == ["text", "code_inline"]:
        kind, separator, label = children[0].content.partition(": ")
        if kind in ("skill", "cli") and separator and label.endswith(" — "):
            return {"kind": kind, "label": label.removesuffix(" — "),
                    "target": children[1].content}
    raise error


def resource_section(tokens: list[Token], body: str, path: str,
                     offset: int) -> tuple[list[tuple[dict[str, str], int]], set[int]]:
    lines = body.splitlines()
    markers = [
        i for i, token in enumerate(tokens)
        if token.type == "html_block" and token.level == 0 and token.map
        and token.content.strip() == RESOURCE_MARKER
        and lines[token.map[0]] == RESOURCE_MARKER
    ]
    if not markers:
        return [], set()
    start = markers[0] + 1
    marker_map = tokens[markers[-1]].map or [0, 0]
    marker_line = marker_map[0] + offset + 1
    if len(markers) != 1 or start >= len(tokens) or tokens[start].type != "bullet_list_open":
        raise invalid("SCHEMA_INVALID", "Expected one resource marker followed by a list.",
                      path, marker_line)
    list_map = tokens[start].map or [0, 0]
    if any(line.strip() for line in lines[marker_map[1]:list_map[0]]):
        raise invalid("SCHEMA_INVALID", "The resource list must immediately follow its marker.",
                      path, marker_line)
    rows = []
    consumed: set[int] = set()
    index = start + 1
    while tokens[index].type != "bullet_list_close":
        opening = tokens[index]
        line = (opening.map or [0])[0] + offset + 1
        end = index + 1
        while tokens[end].type != "list_item_close" or tokens[end].level != opening.level:
            end += 1
        rows.append((body_resource_fields(tokens[index + 1:end], path, line), line))
        consumed.update(range(index, end + 1))
        index = end + 1
    return rows, consumed


def yaml_resource_lines(front: str) -> list[int]:
    # The same source has already passed the strict YAML loader.
    yaml = YAML(typ="safe", pure=True)
    yaml.version = (1, 2)
    node = yaml.compose(front)
    if isinstance(node, MappingNode):
        for key, value in node.value:
            if key.value == "resources" and isinstance(value, SequenceNode):
                return [item.start_mark.line + 2 for item in value.value]
    return []


def merge_resources(existing: list[ResourceDeclaration], body: list[ResourceDeclaration],
                    path: str) -> list[dict[str, str]]:
    merged = list(existing)
    by_target: dict[tuple[str, str], list[ResourceDeclaration]] = {}
    for row in existing:
        by_target.setdefault(row.key, []).append(row)
    for row in body:
        matches = by_target.get(row.key, [])
        if len(matches) == 1 and (matches[0].kind, matches[0].label) == (row.kind, row.label):
            continue
        if matches:
            related = tuple(Diagnostic("IDENTITY_DUPLICATE",
                                       f"Conflicting {prior.origin} resource declaration.",
                                       path, prior.line) for prior in matches)
            raise StackError("invalid", "IDENTITY_DUPLICATE",
                             "Conflicting body resource declaration.", path, row.line, related)
        by_target[row.key] = [row]
        merged.append(row)
    return [row.projection() for row in merged if not row.local_only]


def card_resources(snapshot: Snapshot, path: str, front: str, resources: Any,
                   body: str, offset: int) -> list[dict[str, str]]:
    tokens = markdown().parse(body)
    rows, consumed = resource_section(tokens, body, path, offset)
    lines = yaml_resource_lines(front) if rows else []
    existing = [
        resource_declaration(snapshot, shape(item, "kind label target", path), path,
                             lines[index] if index < len(lines) else None, "YAML")
        for index, item in enumerate(array(resources, path))
    ]
    unique([(row.kind, row.target) for row in existing], path)
    explicit = [resource_declaration(snapshot, value, path, line, "body") for value, line in rows]
    for index, token in enumerate(tokens):
        if index not in consumed and token.map is not None and token.children:
            for target in link_children(token.children):
                link_target(snapshot, target, path, offset + token.map[0] + 1)
    return merge_resources(existing, explicit, path)


def project_card(snapshot: Snapshot, logs: set[str], path: str, data: bytes) -> dict[str, Any]:
    lines = decode(data, path).splitlines(keepends=True)
    if not lines or lines[0].removesuffix("\n").removesuffix("\r") != "---":
        raise invalid("SCHEMA_INVALID", "Card must start with YAML front matter.", path, 1)
    close = next((i for i, line in enumerate(lines[1:], 1)
                  if line.removesuffix("\n").removesuffix("\r") == "---"), None)
    if close is None:
        raise invalid("SCHEMA_INVALID", "Card front matter has no closing delimiter.", path, 1)
    front = "".join(lines[1:close])
    card = yaml_mapping(front, path, 1)
    card.setdefault("resources", [])
    shape(card, "id title summary aliases provider tags related adoption resources uses", path)
    identity = slug(card["id"], path)
    if identity != PurePosixPath(path).stem:
        raise invalid("SCHEMA_INVALID", "Card ID must equal its filename stem.", path)
    for name in ("title", "summary"):
        human(card[name], path)
    slug(card["provider"], path)
    aliases = [normalize(human(alias, path)) for alias in array(card["aliases"], path)]
    if "" in aliases:
        raise invalid("SCHEMA_INVALID", "An alias must have a search term.", path)
    unique(aliases, path)
    for name in ("tags", "related"):
        unique([slug(value, path) for value in array(card[name], path)], path)
    adoption = shape(card["adoption"], "adopted lightweight event_driven", path)
    if any(type(value) is not bool for value in adoption.values()):
        raise invalid("SCHEMA_INVALID", "Adoption fields require YAML booleans.", path)
    body = "".join(lines[close + 1:])
    card["resources"] = card_resources(snapshot, path, front, card["resources"], body, close + 1)
    uses = []
    verified = 0
    for item in array(card["uses"], path):
        use = shape(item, "log_id status evidence", path)
        log_id = slug(use["log_id"], path)
        if log_id not in logs:
            raise invalid("REFERENCE_INVALID", f"Unregistered main Logbook: {log_id}.", path)
        human(use["evidence"], path)
        if use["status"] not in ("trial", "verified"):
            raise invalid("SCHEMA_INVALID", "Use status must be trial or verified.", path)
        verified += int(use["status"] == "verified")
        uses.append(log_id)
    unique(uses, path)
    trials = len(uses) - verified
    return {**card, "path": path, "uses": {"trial_count": trials, "verified_count": verified},
            "score": score(trials, verified), "ready": all(adoption.values()) and verified > 0}


def load_catalog(snapshot: Snapshot) -> set[str]:
    data = snapshot.read(CATALOG)
    if data is None:
        raise invalid("CATALOG_MISSING", "Create catalog.yaml for the Stacks directory.", CATALOG)
    catalog = shape(yaml_mapping(decode(data, CATALOG), CATALOG), "schema_version logs", CATALOG)
    if type(catalog["schema_version"]) is not int or catalog["schema_version"] != 1:
        raise invalid("SCHEMA_INVALID", "Catalog schema_version must be 1.", CATALOG)
    logs = catalog["logs"]
    if not isinstance(logs, dict):
        raise invalid("SCHEMA_INVALID", "Expected a log registry mapping.", CATALOG)
    identities = []
    for key, value in logs.items():
        slug(key, CATALOG)
        path = root_path(value, CATALOG)
        if not path.endswith(".md") or path.split("/")[0] in ("stacks", ".lbkit"):
            raise invalid("PATH_UNSAFE", "Main Logbook must be Markdown outside Stacks and lbkit.", CATALOG)
        info = require_target(snapshot, path, CATALOG, kind="file")
        identities.append((info.st_dev, info.st_ino))
    unique(identities, CATALOG)
    return set(logs)


def load(snapshot: Snapshot) -> Sources:
    logs = load_catalog(snapshot)
    cards = []
    for name in snapshot.members(CARDS):
        path = f"{CARDS}/{name}"
        if not name.endswith(".md") or not SLUG.fullmatch(name[:-3]):
            raise invalid("SCHEMA_INVALID", "Expected a card named <id>.md.", path)
        data = snapshot.read(path, writable=True)
        if data is None:
            raise conflict(path)
        cards.append(project_card(snapshot, logs, path, data))
    cards.sort(key=lambda card: card["id"])
    ids = {card["id"] for card in cards}
    owned_names = set(ids)
    for card in cards:
        for alias in card["aliases"]:
            key = normalize(alias)
            if key in owned_names:
                raise invalid("IDENTITY_DUPLICATE", f"Alias collides with another identity: {alias}.",
                              card["path"])
            owned_names.add(key)
        if any(item not in ids or item == card["id"] for item in card["related"]):
            raise invalid("REFERENCE_INVALID", "Related entries require other existing IDs.", card["path"])
    return Sources(cards, readme_source(snapshot, snapshot.read(README, writable=True)))


def find(cards: list[dict[str, Any]], query: str, ready: bool, tags: tuple[str, ...],
         provider: str | None, kind: str | None) -> list[dict[str, Any]]:
    terms = normalize(query).split()
    hits = []
    for card in cards:
        if ((ready and not card["ready"]) or not set(tags).issubset(card["tags"])
                or (provider and provider != card["provider"])
                or (kind and not any(resource["kind"] == kind for resource in card["resources"]))):
            continue
        fields = [normalize(card[key]) for key in ("id", "title", "summary", "provider")]
        fields.extend(normalize(value) for key in ("tags", "aliases") for value in card[key])
        if all(any(term in field for field in fields) for term in terms):
            hits.append(card)
    return hits


def resources(cards: list[dict[str, Any]], identity: str | None,
              kind: str | None) -> list[dict[str, Any]]:
    hits = [{"card_id": card["id"], "card_path": card["path"], **resource}
            for card in cards if identity is None or identity == card["id"]
            for resource in card["resources"] if kind is None or kind == resource["kind"]]
    return sorted(hits, key=lambda hit: (hit["card_id"], hit["kind"], hit["target"]))


def edit_use(data: bytes, path: str, log_id: str, status: str, evidence: str) -> bytes:
    """Patch scalar ranges or insert one item. Never serialize unrelated YAML."""
    import json

    human(evidence, path)
    if status not in ("trial", "verified"):
        raise invalid("SCHEMA_INVALID", "Unknown use status.", path)
    lines = decode(data, path).splitlines(keepends=True)
    end = next(i for i, line in enumerate(lines[1:], 1) if line.rstrip("\r\n") == "---")
    front = "".join(lines[1:end])
    card = yaml_mapping(front, path)
    rows = card["uses"]
    unique([item["log_id"] for item in rows], path)
    entry = dict(log_id=log_id, status=status, evidence=evidence)
    document = YAML(typ="safe", pure=True).compose(front)
    sequence = next(v for k, v in document.value if k.value == "uses")
    index = next((i for i, row in enumerate(rows) if row["log_id"] == log_id), None)
    newline = "\r\n" if lines[0].endswith("\r\n") else "\n"
    if index is None:
        item = json.dumps(entry, ensure_ascii=False)
        if sequence.flow_style:
            pos = sequence.start_mark.index + 1
            # Insert after the last item, before any trailing comma or comment.
            if rows:
                pos = sequence.value[-1].end_mark.index
                item = ", " + item
        else:
            pos = sequence.end_mark.index
            pos = front.rfind("\n", 0, pos) + 1
            item = " " * sequence.start_mark.column + "- " + item + newline
        front = front[:pos] + item + front[pos:]
        rows.append(entry)
    else:
        if rows[index] == entry:
            return data
        for key, node in reversed(sequence.value[index].value):
            field = key.value
            if field == "log_id" or rows[index][field] == entry[field]:
                continue
            start, stop = node.start_mark.index, node.end_mark.index
            value = status if field == "status" else json.dumps(evidence, ensure_ascii=False)
            if front[start:stop].endswith("\n"):
                value += newline
            front = front[:start] + value + front[stop:]
        rows[index] = entry
    if yaml_mapping(front, path) != card:
        raise conflict(path, "Unexpected card changes.")
    return (lines[0] + front + "".join(lines[end:])).encode()
