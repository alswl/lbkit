# Stacks CLI contract

```text
lb [--root PATH] stack find [QUERY] [--ready] [--tag SLUG]... [--provider SLUG] [--resource-kind KIND] [--json]
lb [--root PATH] stack resources [ID] [--kind KIND] [--json]
lb [--root PATH] stack check [--json]
lb [--root PATH] stack build [--json]
```

Use the shared root option and canonical path resolution. The default is the current directory, with no upward search. An omitted query or whitespace-only query matches every card. Normalize query and candidate fields using Unicode NFKC, casefold, then split on Unicode whitespace. Every query token must be a substring of at least one normalized field among ID, title, summary, aliases, provider and individual tags. Punctuation is literal. Tag filters use exact slug equality and all supplied tags must match. Provider and resource kind use exact equality. All filters combine with AND. `--ready` selects true only. List cards by ASCII ID ascending without rank. Sorting and matching are locale independent.

Resources accepts exact, case-sensitive card ID only. Without ID it flattens resources from all cards. Filter kind before flattening and sort by card ID, then kind, then target by Unicode code point. A known card with no eligible resource returns no match. Unknown well-formed ID also returns no match. Malformed slugs and choices are usage errors.

All commands validate the entire source model and refuse partial results. Find and resources never read the generated index or inspect its freshness. They may validate the README prose and marker boundaries as source while ignoring the owned region's contents. Check compares both expected outputs in memory. Neither command implicitly builds. Generated freshness is a property of check. No command invokes external tooling or creates a runtime or Logbook projection.

## Results and diagnostics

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

Objects are closed and fields listed below are required. Strings are UTF-8, counts and score are integers, paths are relative strings, booleans are JSON booleans. No timestamps, host-dependent absolute paths or version tokens. Results and diagnostics are arrays. Optional future shape changes require a schema version decision.

| Object | Fields |
| --- | --- |
| Envelope | `schema_version: 1`, `command: find\|resources\|check\|build`, `status` from the table, `results: Card[]\|ResourceHit[]\|[]`, `diagnostics: Diagnostic[]`, `updated: string[]` |
| Card | `id,title,summary,provider,path` strings, `aliases,tags,related: string[]`, `adoption` with exactly `adopted,lightweight,event_driven` booleans, `resources: Resource[]`, `uses: {trial_count,verified_count}`, `score: 0..5`, `ready: boolean` |
| Resource | `kind,label,target` strings, with kind from the [source model](../data-model.md) |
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
