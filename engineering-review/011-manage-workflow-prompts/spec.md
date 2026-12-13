# Manage workflow startup prompts

Issue #30 · Proposed for engineering review

## User scenarios and testing

**US1 · P1 · Maintain a workflow.** A maintainer can inspect a named workflow, find the exact docs and startup prompt, diagnose an incomplete template, preview an edit and render both outputs. Under owner decision D1, each child stores its own Markdown file and startup prompt. Its Markdown front matter can name a parent whose structural docs it inherits. Existing in-root docs symlinks remain supported. Selecting one must select its own prompt. An unchanged docs digest alone cannot authorize either edit.

**US2 · P1 · Start once and continue safely.** A run owner starts from a reviewed pair. An old run prompt may contain the only copy of a current goal, restricted grant or human ruling. The owner reviews carried-forward rulings and a diff for any existing Prompt. A missing Prompt can receive its complete startup body once. On continuation the owner sees what was completed and can keep all subsequent human edits.

**US3 · P2 · Adopt an old template.** A maintainer previews migration and reviews the disposition of a missing or ambiguous prompt. Historical runs and their receipts remain readable throughout. Migration preview and interrupted creation recovery ship in v1. Migration writes are deferred.

## Requirements

| ID | Observable requirement |
|---|---|
| FR01 | Manage one docs template and exactly one startup prompt per workflow. Docs own scope, Stage and Task order, skill annotations, dependencies and human gates. The prompt owns startup inputs and invocation. Optional legacy template Thinking and evals have no validity or readiness role. |
| FR02 | Show identities and contents, check the pair, update a selected component, and render both candidates without executing instructions. Preview all writes. Compare all decision inputs and destinations against the reviewed preview on apply. |
| FR03 | Report static skill, dependency and gate findings with source locations and evidence scope. Reuse existing state and parsers. Missing evidence stays unknown. Static success cannot grant execution or satisfy a human gate. |
| FR04 | Before main creation, preserve every effective human goal, grant (including limits, expiry and revocation), and ruling in the current run rulings. Require a human decision on disputed applicability. Verify the persisted values before startup publication. |
| FR05 | Publish the complete body exclusively at the new mind’s layout-derived absent Prompt path. Verify actual host ownership afterward. Preserve any pre-existing target, including an empty placeholder, and report a diff. Preserve the template, main, Thinking, other runs and unrelated host metadata during publication. Existing Run identity always selects resume and excludes initialization of its prompt. |
| FR06 | Preserve #35 main creation and Thinking receipt order, original provenance and bindings. For pair creation, retain the requested logical name independently of the resolved docs receipt across resume and diff. Keep legacy pins readable and reference-only history reference-only. |
| FR07 | Support explicit read-only migration preview. Report exact source, destination, affected workflow names and retained optional files. Preserve all template files during migration review. |
| FR08 | Recover a partially completed operation from durable evidence and actual readback. Identical completed replay has zero writes. Divergence, identity conflict or uncertain delivery blocks the affected write. |

**D1 acceptance (FR01, FR02, FR06, FR07).** Follow declared parents transitively, taking the structure from the terminal docs and the prompt from the requested child. Refuse missing, cyclic or untrusted ancestry. Guard chain membership and digests, including transitive impact for shared writes. An available legacy alias and a declared child must each complete real create, resume and diff. Symlink conversion remains a preview-only proposal.

## Selected engineering approach

D1 is the owner's decision. The Captain selected D2–D5 for this design. The owner approved implementation with create-once Prompt publication.

| Decision | Acceptance boundary |
|---|---|
| D2 · Recovery | Before each effect, durably save the minimum owner-private evidence needed for that operation. After verified completion, erase temporary sensitive bytes under retention policy and retain attribution digests and the original receipt. Existing state remains authoritative. |
| D3 · Publication | Preflight the entire operation before its first effect. Verified absence permits exclusive creation. Existing Prompt publication is deferred. Acceptance requires full exclusive initial publication, preservation of a racing creator and post-index readback of both role paths on the selected mind. |
| D4 · Shared writes | Validate all parent descendants and symlink aliases under the publication guard. Incomplete impact blocks the shared docs write. An existing startup Prompt receives a reviewable diff. |
| D5 · Compatibility | Preserve legacy reads, pins and unshared docs routes. Apply shared protections to every current CLI route reaching the target or its lifecycle metadata. Old binaries cannot enforce the new rules. |

## Success criteria

Across the [acceptance scenarios](quickstart.md), both independent lanes identify the same selected files, preservation outcome and refusal boundary. Every refused or replayed mutation leaves protected bytes intact. In every injected interruption, readback identifies a safe next step or a specific unresolved conflict. A later human edit survives every resume. Existing receipt consumers can still compare their original pinned docs digest. These are proposed acceptance conditions.
