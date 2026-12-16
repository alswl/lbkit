# Design decisions

| Topic | Choice | Trade-off |
| --- | --- | --- |
| Query authority | Parse current source for every operation | A single semantics path and no stale search results. Parsing cost grows with catalog size. |
| Main Logbook identity | Consumer registry slug with unique current path | A rename edits one mapping and preserves every use. An explicit registry has upkeep. Path-only identity splits evidence on rename, and Run identity would require a Run for ordinary Markdown. |
| Evidence mutation | Direct authorized Skill edit with preimage, readback, build and check | Keeps the first-release CLI free of source writes. A structured command could later centralize ownership checks and improve handling for concurrent editors. |
| Generated output | Deterministic projection with ordered per-file replace and explicit rebuild | Consumers may see stale output after interruption. A multi-file transaction would add persistent state and recovery behavior. Queries can already use current source. |
| Parsing | Existing ruamel YAML dependency and add `markdown-it-py>=3,<5` for CommonMark link tokens | Link diagnostics follow rendered Markdown. Adds one direct runtime dependency and requires a locked dependency refresh after implementation authorization. |
| Readiness | Four predicates with independent coverage score | Broad evidence and operational fit remain independently visible. Thresholds are public product policy. |
