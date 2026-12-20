# Stacks metadata

Opt in by creating `stacks/catalog.yaml` at the consumer repository root. The consumer owns the catalog, Markdown cards and main Logbooks. The installer links this contract and the [official lb-stack Skill](../../skills/lb-stack/SKILL.md). Run the CLI from the consumer root or use its explicit root option. Workflow callers choose and issue generic queries as needed.


## Layout and ownership

`stacks/catalog.yaml` is required once the directory exists. `stacks/cards/` may be absent or empty. A card is a direct child `cards/<id>.md`. Directories, other entries and invalid names inside `cards/` are errors, except ordinary dotfiles, which are ignored unless named as a source. Auxiliary docs belong outside `cards/`. A present `README.md` is consumer prose except for its managed region. `index.json` is wholly generated. Paths throughout the CLI are repository-relative POSIX paths.

Parse strict UTF-8 and exactly one YAML mapping per catalog or front matter, with no BOM, duplicate keys, aliases, anchors, custom tags, merge keys or unknown fields. Require YAML 1.2 booleans and typed scalars. IDs, provider and tags are ASCII slugs matching `[a-z0-9]+(?:-[a-z0-9]+)*`. Human strings are single-line, nonblank, trimmed, and free of control characters. Examples are LF. Markdown outside edited regions may use LF or CRLF and survives byte for byte.

## Catalog and card

```yaml
schema_version: 1
logs:
  meadow: projects/meadow/main.md
  harbor: projects/harbor/main.md
```

Both keys are required. `logs` is a mapping of immutable consumer-assigned slugs to unique repository-relative existing regular `.md` files outside `stacks/` and `.lbkit/`. The consumer attests that each is the main Logbook. Registration does not depend on Run initialization, sidecars, synchronization or project inference. For relocation, keep the slug and update its path in the same consumer change. Never reuse a retired slug for another Logbook. A missing old path fails validation until the registry is repaired. Duplicate paths, including hard-linked aliases, are invalid. Remove unused registry entries only after removing any references. Log contents are never parsed or edited by Stacks.

```markdown
---
id: pine-relay
title: Pine Relay
summary: Routes local events.
aliases: [wood relay]
provider: pine-labs
tags: [events]
related: []
adoption:
  adopted: true
  lightweight: true
  event_driven: true
resources:
  - kind: docs
    label: Handbook
    target: https://docs.example.org/relay
uses:
  - log_id: meadow
    status: verified
    evidence: Recorded successful delivery.
---
# Pine Relay

Consumer notes.
```

All displayed fields except the optional `resources` array are required. Arrays may be empty. `id` must equal the filename stem and is the durable card key. Title and summary explain the card, aliases are search terms, provider identifies the publisher, tags are filter keys, and related gives exact existing card IDs without self references or duplicates. Tags are unique. Normalized aliases are unique across all cards, including within a card, and may not collide with any card ID. Title duplication is allowed. Filename or ID replacement creates a new identity and requires its related links to be edited explicitly. Front matter opens on the first line with `---` and closes at the next standalone `---`.

Adoption booleans express the consumer's operational assessment and are never
inferred from uses. The card body can hold implementation steps, acceptance conditions, and
applicability alongside its resource links. The catalog continues to register
main Logbook identities.

### Resource declarations

The optional legacy YAML `resources` array still accepts `kind`, `label`, and
`target`. In the body, opt in with one exact top-level resource marker followed
by an unordered list. The heading is optional and may be localized.

```markdown
## Resources

<!-- lb-stack:resources -->

- docs: [Handbook][handbook]
- repo: [Source](https://code.example.org/pine/relay)
- skill: Review delivery — `example/review`
- cli: Run import — `cedar ingest`

[handbook]: https://docs.example.org/relay
```

Use one single-line, unnested item per declaration. A docs or repo item uses
one inline or reference-style link with a plain label and no link title.
A skill or cli item uses a plain label, a spaced em dash and one code span.
The next top-level block ends the list. Ordinary links, images, and code
examples outside the region provide context and do not enter resource queries.

| Kind | Targets |
| --- | --- |
| `docs` | HTTP(S), a repository file, or a syntax-only local file URI |
| `repo` | HTTP(S), a repository directory, or a syntax-only local file URI |
| `skill` | One lowercase ASCII slug or exactly two such slugs separated by `/` |
| `cli` | Space-separated ASCII command words matching `[a-zA-Z0-9][a-zA-Z0-9_-]*` |

HTTP(S) targets require an ASCII DNS hostname, valid port and percent escapes,
and no credentials, whitespace, control characters or backslashes. Stacks
does not contact a URL, check Skill installation or execute a command.

YAML file paths are repository-relative and reject leading slash, backslash,
empty, dot or parent segments, percent encoding, fragments and query strings.
Body resource paths are relative to the card, decode once and may traverse
parent segments within the checkout. They reject encoded separators,
absolute paths, queries, fragments and unsafe characters. The projection
uses repository-relative paths. Both forms check type and reject symlink
traversal, including a directory subsequently removed by a parent segment.
Ordinary Markdown links in card prose and handwritten README still use the
containing document as their base and may include fragments. CommonMark
links and images are checked. Raw HTML and code examples are outside link
validation.

A `file://` declaration accepts an absolute POSIX path and empty authority or
`localhost`. Remote authorities, UNC, query, fragment, credentials, invalid
encoding, encoded separators and control characters are rejected. Stacks
validates URI syntax without reading, probing or resolving its target, and
omits the declaration from query results, resource filters and generated
indexes. The original card still contains what the author wrote. Use
repository-relative links when a file needs a portable query result.

YAML exact duplicates by `(kind,target)` remain errors. For comparisons involving
body declarations, identical kind, canonical target and label coalesce.
The YAML representation and order take precedence and new body entries append
in first-declared order. Comparison folds URL scheme and DNS host casing and
preserves the remaining address spelling. Relative paths compare by their
validated repository path. Conflicting label, conflicting address kind or
ambiguous legacy matches produce `IDENTITY_DUPLICATE` diagnostics for the
source declarations. Errors involving file URIs omit the addresses.

## Evidence and scoring

A use is keyed by `(card id, log_id)`. Each list item has exactly the three fields shown. `status` is `trial` (an actual trial without a currently established passing verification) or `verified` (an observed passing verification). `evidence` is a short factual statement citing what was observed and may include a locator as plain text. The verified target is the current use, not a rank retained forever. A new failed or inconclusive rerun supersedes a prior pass only when explicitly authorized and observed. Unexecuted plans and absent evidence do not create a row. Repeat identical evidence without editing. Update changed evidence in place and reject duplicate rows. There is no attempt history in the card.

Evaluate the following in descending order of score. Counts are distinct registered main Logbooks after validation and each verified row counts as one use.

| Score | Condition |
| --- | --- |
| 5 | Three or more verified uses |
| 4 | Two verified uses |
| 3 | One verified use |
| 2 | Zero verified uses and at least two trials |
| 1 | Zero verified uses and exactly one trial |
| 0 | No uses |

`ready = adopted AND lightweight AND event_driven AND verified_count > 0`. Multiple trials do not satisfy the fourth predicate. Replacing a verified row can reduce maturity and change readiness. Keep results distinct when multiple cards refer to one Logbook.

## Commands

```text
lb [--root PATH] stack find [QUERY] [--ready] [--tag SLUG]... [--provider SLUG] [--resource-kind KIND] [--json]
lb [--root PATH] stack resources [ID] [--kind KIND] [--json]
lb [--root PATH] stack check [--json]
lb [--root PATH] stack build [--json]
lb [--root PATH] stack use CARD --log-id ID --status trial|verified --evidence TEXT (--dry-run | --expect-preview TOKEN) [--json]
```

Use the shared root option and canonical path resolution. The default is the current directory, with no upward search. An omitted query or whitespace-only query matches every card. Normalize query and candidate fields using Unicode NFKC, casefold, then split on Unicode whitespace. Every query token must be a substring of at least one normalized field among ID, title, summary, aliases, provider and individual tags. Punctuation is literal. Tag filters use exact slug equality and all supplied tags must match. Provider and resource kind use exact equality. All filters combine with AND. `--ready` selects true only. List cards by ASCII ID ascending without rank. Sorting and matching are locale independent.

Resources accepts exact, case-sensitive card ID only. Without ID it flattens resources from all cards. Filter kind before flattening and sort by card ID, then kind, then target by Unicode code point. A known card with no eligible resource returns no match. Unknown well-formed ID also returns no match. Malformed slugs and choices are usage errors.

All commands validate the entire source model and refuse partial results. Find and resources never read the generated index or inspect its freshness. They may validate the README prose and marker boundaries as source while ignoring the owned region's contents. Check compares both expected outputs in memory. Neither command implicitly builds. Generated freshness is a property of check. No command invokes external tooling or creates a runtime or Logbook projection.

## Results and diagnostics

The catalog response schema below covers find, resources, check and build.
For the separate source edit response see [authorized evidence edits](#authorized-evidence-edits).

For a syntactically valid invocation, `--json` writes exactly one UTF-8 object plus LF to stdout even on domain error, with empty stderr. Text mode prints domain errors to stderr and successful results to stdout. Click usage errors produce exit 2 with a text diagnostic on stderr and no result, including with `--json`. Output selection cannot change exit status. Help uses normal Click behavior.

| State | Exit | Commands and meaning |
| --- | --- | --- |
| `ok` | 0 | Query hits, check with cards and current outputs, or successful build with cards |
| `empty` | 0 | Valid catalog with zero cards. For check only after freshness is established |
| `no_match` | 0 | Nonempty valid catalog with zero query results |
| `missing` | 3 | No `stacks/` at the resolved root |
| `invalid` | 1 | Present but invalid source, including missing catalog, invalid markers or unsafe paths |
| `stale` | 1 | Check only. Valid source with a missing or byte-different generated target or region |
| `conflict` | 4 | Observed concurrent change or busy writer during admission, read or publication |
| `io_error` | 3 | Root, file access, staging, publication or durability failure |

Precedence is invocation, root/access or conflict, absent directory, invalid source, stale on check, then empty or hit evaluation. A directory occupying an output filename is invalid. A missing README is valid source. Check reports that README and index if both absent. Existing README without markers is valid source with an append-only pending region. External interruptions can bypass normal result emission. Shell status for termination is owned by the shell.

### JSON schema v1

The shape is unchanged. Target values also support HTTP and namespaced Skill
identifiers. Syntax-only file URI declarations never appear in this schema.

Objects are closed and fields listed below are required. Strings are UTF-8, counts and score are integers, paths are relative strings, booleans are JSON booleans. No timestamps, host-dependent absolute paths or version tokens. Results and diagnostics are arrays. Optional future shape changes require a schema version decision.

| Object | Fields |
| --- | --- |
| Envelope | `schema_version: 1`, `command: find\|resources\|check\|build`, `status` from the table, `results: Card[]\|ResourceHit[]\|[]`, `diagnostics: Diagnostic[]`, `updated: string[]` |
| Card | `id,title,summary,provider,path` strings, `aliases,tags,related: string[]`, `adoption` with exactly `adopted,lightweight,event_driven` booleans, `resources: Resource[]`, `uses: {trial_count,verified_count}`, `score: 0..5`, `ready: boolean` |
| Resource | `kind,label,target` strings, with kind from the [source model](#catalog-and-card) |
| ResourceHit | `card_id,card_path` strings plus the three Resource fields at the same level |
| Diagnostic | `code,message` strings, `path: string\|null`, `line: integer >= 1\|null` |

Results are nonempty only for successful find or resources. Preserve card resource order inside a Card. Diagnostics sort by path (null first), then line (null first), code and message by code point. `updated` only lists successfully replaced files, in build publication order, including on failure. A failure after replacement but before directory fsync still lists that file. Success statuses have empty diagnostics. Each failure has at least one. Stable diagnostic codes are `STACKS_MISSING`, `ROOT_ERROR`, `CATALOG_MISSING`, `SCHEMA_INVALID`, `IDENTITY_DUPLICATE`, `REFERENCE_INVALID`, `PATH_UNSAFE`, `MARKER_INVALID`, `GENERATED_STALE`, `WRITE_CONFLICT` and `IO_ERROR`. Use file and one-based source line when attributable, null otherwise. Messages describe repair context and are for humans. Stale emits one diagnostic per stale output.

```json
{
  "schema_version": 1,
  "command": "find",
  "status": "ok",
  "results": [
    {
      "id": "pine-relay",
      "title": "Pine Relay",
      "summary": "Routes local events.",
      "provider": "pine-labs",
      "path": "stacks/cards/pine-relay.md",
      "aliases": [
        "wood relay"
      ],
      "tags": [
        "events"
      ],
      "related": [],
      "adoption": {
        "adopted": true,
        "lightweight": true,
        "event_driven": true
      },
      "resources": [
        {
          "kind": "docs",
          "label": "Handbook",
          "target": "https://docs.example.org/relay"
        }
      ],
      "uses": {
        "trial_count": 0,
        "verified_count": 1
      },
      "score": 3,
      "ready": true
    }
  ],
  "diagnostics": [],
  "updated": []
}
```

```json
{
  "schema_version": 1,
  "command": "resources",
  "status": "ok",
  "results": [
    {
      "card_id": "pine-relay",
      "card_path": "stacks/cards/pine-relay.md",
      "kind": "docs",
      "label": "Handbook",
      "target": "https://docs.example.org/relay"
    }
  ],
  "diagnostics": [],
  "updated": []
}
```

```json
{
  "schema_version": 1,
  "command": "check",
  "status": "stale",
  "results": [],
  "diagnostics": [
    {
      "code": "GENERATED_STALE",
      "message": "Run lb stack build.",
      "path": "stacks/index.json",
      "line": null
    }
  ],
  "updated": []
}
```

```json
{
  "schema_version": 1,
  "command": "build",
  "status": "ok",
  "results": [],
  "diagnostics": [],
  "updated": [
    "stacks/README.md",
    "stacks/index.json"
  ]
}
```

### Text output

Output one line per hit, use LF and literal tab delimiters. Source string rules prevent tab injection. Allowed state messages and format follow. Domain errors print one line per diagnostic with `CODE path[:line] message`. Use `-` for null path and omit a null line.

| Case | Output |
| --- | --- |
| Find hit | `ID<TAB>TITLE<TAB>PATH<TAB>score=N<TAB>ready=yes\|no` |
| Resource hit | `ID<TAB>KIND<TAB>LABEL<TAB>TARGET<TAB>CARD_PATH` |
| Empty | `Stacks catalog is empty.` |
| No match | `No matches.` |
| Check ok | `Stacks check passed.` |
| Build ok | `Stacks build updated N file(s).` |

An empty build prints the empty message then the build count. On build domain failure, print diagnostic lines and one `Updated PATH` stderr line for each path already published.

## Build and recovery

### Output bytes

Publish `stacks/README.md` first, then `stacks/index.json`. The index is an object with `schema_version: 1` and `cards: Card[]` from the [CLI schema](#json-schema-v1), sorted by ID. Encode UTF-8 JSON with sorted keys at all levels, literal Unicode, two-space indent, standard JSON escaping and exactly one terminal LF. It represents the public Card projection, so a source edit with the same projection need not change the index.

README uses one exact standalone marker pair outside fenced code, in opening then closing order.

```markdown
<!-- lb-stack:begin -->
| Card | Score | Ready |
| --- | --- | --- |
| [pine-relay](cards/pine-relay.md) | 3 | yes |
<!-- lb-stack:end -->
```

Render rows by ascending ID from the same Card list, with no rows for an empty catalog. Use LF between all generated lines, including the line after the opening marker. Detect marker lines with optional CR before LF for existing documents. Preserve the marker lines and all bytes outside the region. A marker-like spelling other than the two exact lines is ordinary prose. Lone, reversed, duplicate or nested exact markers are invalid. Source links in the owned region are excluded from input validation. For a README without markers, append a newline if its last byte is neither LF nor absent, then append one LF, both marker lines, and the region. Refuse if the appended markers would occur inside an unclosed code fence. For a missing README begin with `# Stacks\n\n` followed by the marked region. Build creates no source folder, card or catalog.

### Publication safety

1. Acquire a nonblocking exclusive advisory lock on the existing `stacks/` directory inode using `flock` on supported POSIX filesystems. Hold it until cleanup. Other builds fail with `WRITE_CONFLICT`. Document that a consumer must avoid simultaneous unmanaged edits to README during publication. Reads take no writer lock.
2. Open beneath the resolved root using directory-relative handles and no-follow semantics. Snapshot source directory membership, file identities and relevant bytes, link target identities and output preimages. Render and validate every target before changing either. Read commands recheck their inputs before returning and report observed changes as conflict. Check also rechecks output preimages. They create no lock or temporary files.
3. Stage changed bytes in exclusive same-directory files reserved as `.lb-stack-tmp-<32 lowercase hex>`, preserving regular file permission bits on replacements and using ordinary umask for new outputs. Fsync staged files. Keep unchanged targets untouched. Recheck source snapshot, parent identity and outstanding target preimages before each replace. A build checks already replaced targets against expected new bytes. Use atomic per-file replace and fsync the containing directory after each replace. Check the inputs and outputs again before success.
4. Abort on observed changes or I/O error. Delete only this invocation's staging files in ordinary cleanup. A killed process can leave a reserved temp file in `stacks/`. Subsequent invocations ignore reserved staging names and never read or publish them. A maintainer may delete abandoned files once builds have stopped. Recovery reruns build from current validated source. No rollback of published files, automatic restore or journal replay.

This is a two-output convergent publication. A crash between replacements may expose a mixed pair and check reports the stale output. Query remains independent of projection. Build preimage checks detect observed edits and provide no atomic compare-and-replace against nonparticipating editors in the interval between the final comparison and rename. The consumer owns the exclusive edit window for README. The authorized Skill similarly requires exclusive edit authority for its card when committing an evidence change. No lock file or writes outside the Stacks directory are needed.

## Authorized evidence edits

Use [lb-stack](../../skills/lb-stack/SKILL.md) to confirm the main Logbook
registration and review the factual evidence. Keep an exclusive edit window.
Preview a single row before applying the exact reviewed request.

```sh
lb stack use pine --log-id meadow --status trial --evidence "Trial recorded" --dry-run --json
lb stack use pine --log-id meadow --status trial --evidence "Trial recorded" --expect-preview "$PREVIEW" --json
```

Use the returned `preview` as `PREVIEW`. The token binds the original bytes,
file and directory identities, catalog mapping and intended change. The source
edit shares the build lock. Duplicate keys, links, unregistered uses, blank
evidence and concurrent changes prevent publication. Keep every unrelated
row and Markdown byte intact. A fresh preview of identical evidence gives
`changed: false` and applying it leaves the file untouched.

Read `diff`, `changed`, `saved` and `sync_required` separately. A preview
reports projected freshness. A save updates only the card. Exit 0 includes
unchanged results, 2 indicates usage, 3 a missing target and 4 a refusal.
On failure inspect `effects.saved` and reread the source before retrying.
Rebuild stale outputs with `lb stack build --json`, then verify with
`lb stack check --json`. Retry a failed build or check independently.
Never modify a Run, main Logbook or installed source during this operation.
