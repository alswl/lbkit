# Logbook Structure and Write Conventions

Read the consuming repository's root `AGENTS.md` for its boundaries before editing. Changing completion status based on new evidence requires running the [lb-update](../../skills/lb-update/SKILL.md) verification flow; changing dependencies or scope requires applying the [coordination rules](coordination.md). The Overview goal belongs to Admiral. Stages use their title, ordered tasks and completion conditions; do not generate an independent Stage goal or block on its absence. Historical human-authored Stage goals remain protected. Agents may transcribe an explicitly supplied goal verbatim, recording its source in Thinking; otherwise keep draft placeholders and offer suggestions separately.

## Page Structure

A logbook uses one H1, with H2 preferred for the body. When an H3 is truly needed, explain why and get human confirmation first; avoid H4. Large blocks of project prose are written by the human; agents may maintain terminology, the authorized directories, confirmed todos, and a few fact snippets — the model judges the local scale rather than mechanically counting words. Goal text is human-authored, including verbatim transcription from an explicit request. When creating a logbook, adapt the [logbook template](../../skills/lb-plan/assets/logbook-template.md) instead of mechanically keeping inapplicable stages.

Existing heading text and numbering at all levels are maintained by the human; agents must not rewrite them for reordering, polishing, or formatting. The one exception is swapping the emoji before a delivery-stage H2 heading per the status rules — the rest of the heading stays unchanged.

H2 order: Overview → project delivery or acceptance stages → a project close-out section only when there is genuinely additional information.

- The Overview records goals, non-goals, project-level human entry points, and working directories. Do not add a global progress checklist or SKILLS section. Skills appear only under their owning todos: four spaces followed by ``- 技能：`/example-skill`、`/another-skill` ``, without purpose or conditions. Progress, blockers, and decisions use the existing places in their stages, avoiding two "next item" lists; when no natural place exists, a brief fact may be added near the relevant item, without adding sections or rewriting large prose because of it. Working directories include by default the project directory this logbook belongs to and its existing contents; other specific directories on the local or remote machines are registered only after explicit user approval, and execution, clones, reports, and candidate artifacts never exceed the registered directories.
- Only delivery and acceptance stages use numbers like `Stage 01`, following the names and order of the existing real specs or workflows; explanatory sections are not numbered, and an umbrella spec does not double as a delivery stage. To insert a stage between two existing ones, append one lowercase letter to the earlier number (`Stage 03b`) instead of renumbering existing stages.
- Within a Stage, use the H2 title/status, applicable related links and ordered tasks with completion conditions. Keep the overall goal in Overview; no independent Stage goal or goal-fill gate is generated. Preserve historical human-authored Stage goals unless explicitly authorized to remove them.
- Fact updates go first to the corresponding item or an existing record location; the model judges the wording and placement of short status sentences, evidence references, and small snippets itself, without seeking confirmation for every label or fragment. Large explanatory prose, new sections, and restructuring go to the human. Companion records (thinking in mind-forge) stay concise too; do not use them to ghostwrite large blocks of project prose.

Before carrying out a change, establish its authorized result, scope, dependencies and applicable verification and recovery conditions. Investigation is an input, not an extra universal stage. Choose delivery gates from the actual work: a study, article, event or environment change need not follow a software release process. Do not insert another approval for routine preparation already covered by the current request.

Repository specs hold the design body under the [design contract](coordination.md#design-state-and-execution-readiness). Keep the responsible party’s reported deliverable pointer and scheduling dependencies in the Logbook and concise attributed decisions or confirmation references in Thinking. Missing required design belongs in the route as a pending delivery Task.

## Working Directories

The `工作目录：` block in Overview is a two-level list: the first level is a backticked stable machine name, and the second level has one backticked path per line indented two spaces. Legacy `local` and remote-labelled groups remain readable; do not rewrite an explicitly named group back to location-dependent labels. The same path existing on different machines must be listed separately under each machine.

```md
工作目录：

- `machine-a`
  - `~/ws/example.org/sample-app`
- `machine-b`
  - `~/ws/example.org/sample-app`
```

Directory paths are absolute paths on that machine or home-relative paths starting with `~/`; `~` always refers to the user home of the machine in that group. Paths go down to the approved directory root — no files, globs, repository shorthands, or unresolved variables — and no trailing `/`. Do not mix purpose, status, or permission notes into list items; necessary notes go outside the list. A machine with no directories gets no empty group. This logbook's project directory is in scope by default and need not be repeated as a machine path; if there are no other directories, the whole block reads exactly `工作目录：无额外目录（仅本日志项目目录）`.

Keep the host’s permissions for reading design references, writing design and executing business changes distinct in existing authorization records outside the directory path list. Directory registration and read permission do not grant write or execution permission. Existing directory approval need not be repeated. lb coordinates using owner-reported pointers and status.

Formatting normalization is not authorization expansion: adding directories, removing directories, and changing machine ownership are maintained or confirmed by the user. Only adding backticks to confirmed entries, unifying indentation, or removing a trailing `/` — with machine and actual directory identity unchanged — counts as a formatting fix. For old logbooks not yet migrated, verify machine ownership from the original records; this format alone must not be used to presume that a bare path belongs to `local` or to some remote machine.

## Checklist Items and Ownership

New Logbooks and requested revisions of existing drafts are written for review before confirmation. A current request to create or draft the supplied Logbook route authorizes saving proposed result-oriented wording for its unfinished agent tasks. Design decisions may remain pending and do not prevent saving the draft; confirmation and execution still need their applicable authorization. Permission limited to coordination proposals in Thinking does not authorize Logbook writes, task additions or write previews. Existing confirmed routes accept only changes within that planning authorization; proposed scope additions, reordering or new acceptance obligations stay in Thinking until decided. Operations by the same owner delivering the same result are not split into items; when the owner or the acceptance gate changes, split into sequential tasks, still advancing serially in checklist order.

An unfinished agent-owned todo may be rewritten locally from an explicit human decision via `task rewrite`, preserving position, ownership and evidence correspondence. A request authorizing that Logbook-draft write is a decision source for proposed result/verification wording; the human need not supply each replacement line. Merely asking to propose a revised route in other records grants no task-write permission. Preserve protected human tasks and distinguish proposed criteria from confirmed acceptance. A changed result requires rechecking applicability; never carry a completed verdict into a different result. Unconfirmed proposals do not replace the current route.

Human-owned items use a trailing `👱` or the historical `人工验证：` prefix. Their first lines remain human-maintained unless the human explicitly confirms the exact rewrite through `task rewrite --confirmed`. An agent may record `[ ] → [/]` only when the human has actually begun the work or review; without explicit human confirmation it may not complete, cancel or revert the item. Apply an explicit, attributable ruling from the authorized human directly when it still covers the current Task, candidate, conditions and proposed write. Use the applicable state command with `--confirmed`; identified Tasks use semantic actions. A source records what was decided. Check current write authority separately. Treat approval, bounded waivers and accepted deviations as scoped decisions and keep observed FAIL and NOT_RUN results intact. Partial rulings cover only the matching items. Ambiguous replies and merge notices leave the decision open. Use a fresh document token for legacy writes only. The flag changes only the ownership restriction, not CAS, dependencies, valid transitions or preflight gates. In-progress is neither acceptance nor permission to cross the gate. Artifacts and other notes require explicit human confirmation and `--confirmed` to append to human items. Without confirmation the exception is a short `状态：` sub-line (`task note --kind 状态`) recording a fact the coordinator verified, such as credentials being ready or a merge having landed, with the first line and checkbox untouched. Other unconfirmed handoff facts go on the preceding agent item or in Thinking. Confirmed annotation replacement still requires the selected task and exact same-kind line; confirmed rewrite preserves identity and ownership and requires an unfinished task. The narrow `task resolve` exception records a sourced human disposition of an already `[-]` item, without changing its checkbox.

Keep main-logbook sub-items minimal: status, actionable blockers, skill names and actual human delivery entries. Coordination decisions/recovery belong in existing Thinking; detailed business checks and records follow host ownership. No framework source index is required.

Each item describes one provable, durable project result and uses exactly one category prefix: `设计：`, `开发：`, `测试：`, `部署：`, `验证：`, `人工验证：`. Categorize by result, not by transient method; do not create separate category headings. Execution actions of operational workflow-run instances use the `执行：` prefix instead of a category prefix.

Todos use a concise first line and applicable indented details: the first line is one short sentence (action and object), with paths, skill names, and authorization boundaries on a 4-space-indented sub-line; the skill's built-in routines (lint, index registration, feedback handling) are not written out. `🔀` parallel batches: adjacent tasks marked `🔀` after the checkbox form one concurrency batch by default, and unmarked tasks are serial gates; a human item whose result later agent items do not need may carry the sub-line `状态：🔀 可越过：<why later agent items do not depend on it>` instead, since its first line is human-owned (who adds it and how advancement treats it: [lb-plan](../../skills/lb-plan/SKILL.md), [lb-push](../../skills/lb-push/SKILL.md)); the judgment must check cross-repository read/write dependencies (when one reads and the other writes the same file, they must not run concurrently); detailed wave notes go into prompt/thinking, not the body.

Checklist items are agent-executed by default, with no ownership marker. Human-owned items carry a trailing `👱` or the `人工验证：` prefix. `🤖️` in historical logbooks reads as agent ownership; it need not be migrated or removed.

Waiting on human help such as a login does not automatically transfer ownership of the original result: the original item stays incomplete with the blocker noted; classification and ownership markers change only when the result is explicitly handed to the human. Do not create new tasks without confirmation just to express a blocker.

Items not started are `[ ]`; items an executor agent has taken but that have not yet passed acceptance are `[/]`, including running, blocked, failed pending handling, or returned pending acceptance. Blocker reasons are recorded in short text; accepted items are not pushed back to not-started. Once evidence is sufficient, lb-update sets `[x]`; runtime state alone never decides a checkbox. Where feasible, put the evidence link or immutable identifier near the corresponding item, with the marker still at end of line. Detailed execution steps stay in the responsible project's working records. Artifact lines are optional: include a result only when it is useful to the human recipient. Prefer the actual durable delivery entry; do not add one line per work package or report. Artifact and related-link lines keep only entities that serve acceptance of this logbook: local deliverables, PRs, and the return report or work package in the responsible repository; generic URLs such as a repository home page add nothing, since the working directories already say where the repository is. For a deliverable on the coordinator's machine, give a clickable `file:///` absolute path next to its commit or branch identity; use a remote link only when the file is not on this machine or must be shared externally, and label temporary locations such as `/tmp` as unarchived. Source details may be referenced through `existing host records`; originals remain at their authoritative locations. Before cleanup, eliminate references that depend solely on temporary resources, under the host record rules.

## Status and Links

A delivery Stage intentionally held empty may declare one visible, unindented
line `Stage placeholder: <reason>` or `阶段占位：<reason>` in its H2 section.
The reason must be nonempty and the Stage must have no Tasks. Omit the
declaration when authorized work is added. The declaration produces a check
notice and leaves Stage status under the usual rules for an empty Stage.
Authorization for later work follows the existing route and execution rules.

Stage headings use `🛫` not started, `🚧` in progress, and `✅` closed. All `[x]` means accepted completion. A stage containing `[-]` may close only when every such item has a valid, task-bound disposition with actor/source attribution and every other item is `[x]`; display “closed with cancelled/not-applicable items” rather than claiming all criteria passed. Unresolved `[-]` never implies a pass, and it is not a pending human job either: when finding the next item, skip it and continue in document order; it does not block advancement. Unstarted items remain 🛫; active or partially completed work remains 🚧. Unknown states are not inferred.

Use `task resolve --as human-cancelled|not-applicable --decision <source> --note <reason>` for an existing `[-]` after an explicit applicable human ruling. In a unified Run, the CLI stores a readable `处置：` / `Resolution:` sub-line ending with `[task-sha256:HEX]`, which records the original task-text digest. It retains an existing Task ID and adds one only when needed. Legacy sidecar records remain compatible when their saved digest and uniquely matching readable decision verify the unchanged task. A bare readable line without reliable original basis cannot close the task. See the [CLI disposition contract](lb-cli.md) for compatibility and recovery. The calling skill must verify the ruling because the CLI cannot authenticate the decision maker. Changing the task text invalidates the disposition. The CLI has no force-close flag. Only explicit todos determine stage status.

For authorized Stage or summary maintenance, preview `bin/lb log sync LOG --dry-run` and apply after checking the proposed change. In a unified Run, omit the document token and explicitly run `bin/lb log sync-state LOG` after the authorized document edit batch. Projection refresh alone does not authorize editing Stage markers or summaries. In a legacy Logbook, supply `--expect-version TOKEN` from current context for both preview and apply. Use the CLI for the machine-readable segment and preserve human commentary. See [lifecycle operations](lifecycle-operations.md) for summary creation and ownership rules. The status line splits at the first `——`: the first half is the script-maintained machine-readable segment (`状态：<emoji> <首个未验收交付阶段>[ · 🔮 待讨论 N 项 · 下一项：<待办原文>]`), and a narrative line not starting with an emoji is treated as human prose and left untouched; the second half is human commentary. The summary only mirrors the ordered checklist and stage statuses — it is not a second task queue or an independent completion basis.

`💬` marks a todo added from the human owner's feedback (spec review, product walkthrough): when adding such a todo, give it the sub-line `来源：💬 负责人 <date> <feedback point>` so feedback-driven rework stays distinguishable from planned work. The first line is unchanged, the marker is optional, and the CLI does not parse it.

`🚨` marks unplanned items that need the human owner's handling, without which progress is impossible: place it at the very front of the item body, stating the exact action the human must take and the clearing condition; reporting in conversation does not substitute for writing it back. Human todos already marked `👱` in the plan are expected gates, visible through checklist status, and get no extra `🚨`; blockers an executor is handling itself, or waiting on returns, are recorded as ordinary blocker facts. Once `🚨` clears, remove the marker immediately; the original result stays unchecked until its delivery acceptance.

`🔮` marks pending-discussion blockers produced by [lb-preflight](../../skills/lb-preflight/SKILL.md) from feasibility analysis and written in after human confirmation, placed near the corresponding todo or as its indented sub-item (`- [ ] 🔮 待讨论：<一句话> @<仓库>`). While any todo or sub-item carries `🔮`, the whole logbook must not advance: every write command of `bin/lb` (`log sync`, `task update`, `task artifact`, `task add`, `task note`, `task rewrite`, `task resolve`, `link add`, `link rewrite`) refuses, and `log check` reports `PREFLIGHT_BLOCKER`. The only way to clear it is the human adjudicating in the logbook in person (rewriting it as an ordinary todo, handling it separately, or removing it); `🔮` does not change the owning item's acceptance semantics and is neither `🚨` nor `⏳` — the three are not interchangeable. Preflight findings go in the bound Thinking record, with original evidence pointers in `existing host records` when needed; neither is a second task list. This project gate does not block independently authorized repository maintenance.

Key links live in the stage that uses them; only project-level entries go at the top. `相关链接` holds one accessible Markdown link per line; link planning and handoff requirements are in [lb-plan](../../skills/lb-plan/SKILL.md) and [lb-push](../../skills/lb-push/SKILL.md). No bare paths, bare numbers, or "to be added" placeholders; for missing links, note the existing companion record for now. The body links evidence by stable identity instead of pasting URLs repeatedly. Sample addresses from templates must be replaced or removed and never count as real evidence. For workflow-run instances, template info (`workflow`, `prev-run`) goes in the front matter at the top and neither front matter nor the body maintains a skills inventory; `链接：` registers only this run's outputs (archives, PRs, daily reports, etc.), and the block is omitted when nothing has been produced yet.

## Write Protection

Re-read the target block before writing, preserving user edits and private feedback. When the item a return corresponds to has been rewritten or deleted, verify ownership first — never update by a stale line number.

Write-backs happen as local diffs, preserving human prose and existing structure. Status queries may sync emoji and a few fact snippets but not checkboxes or acceptance verdicts; when read-only is explicit, nothing is written. The model judges which local maintenance is necessary; repeated small edits must not accumulate into rewriting large prose. For wide-ranging adjustments, state the gap and hand writing to the human.

Formatting must not change checklist order, thresholds, dependencies, ownership, or completion semantics. Only lb-plan changes the route, including task membership, intended results, planned responsibility, skill chains, goals and acceptance criteria, even when the user supplies exact replacement wording. lb-update records current facts, results and existing Task state against that route; evidence verification does not authorize redefining it. Pause/resume and actual blockers preserve task identity, position and prerequisites. Parallel returns update in their original order, not reordered by completion time.

Use short sentences, familiar words, and short lists; tables, when needed, have at most three columns. Explain local abbreviations and benchmark names on first use; keep numbers, thresholds, and identifiers accurate. Delete narration already covered by specs, work packages, or linked evidence; do not write "today"/"next steps" session chatter. Choose the document backend per the [configuration contract](configuration.md); the mind-forge location is given by the host's `lbkit.yaml` key `settings.documents.mind_forge_guide`, and managed logbooks require mind-forge with Prompt/Thinking bindings. Low-level CLI parsing remains usable on Markdown for inspection and migration.

## Markdown vocabulary

The parser maps display labels to semantic fields. Supported pairs are `技能` / `Skills`, `来源` / `Source`, `验收` / `Acceptance`, `处置` / `Resolution`, `状态` / `Status`, `产物` / `Artifact`, `阻塞` / `Blocker`, `交接` / `Handoff`, `工作目录` / `Working directories`, `待办` / `Todo`, and `相关链接` / `Related links`. Field labels accept ASCII or full-width colons; English labels are case-insensitive. Existing human prose is preserved.

Stage states are semantic values. Existing markers remain valid; optional text markers `pending`, `active`, and `settled` map to the same states. Sync preserves a stage's marker family. An unmarked stage defaults to the historical emoji family. Page summaries preserve their field spelling and marker family, and human prose after `——` (Chinese) or `--` (English). A settled stage can include explicitly resolved cancellations and is not necessarily a successful delivery.

For newly inserted notes, the first recognized field label selects Chinese or English. If no field exists, CJK prose selects Chinese; otherwise English is used. This is a documented bilingual default, not general language detection. `Human review:` and `Human verification:` are English aliases for the historical human-review prefix; the existing human-owner marker still applies.

Skill annotations accept mixed bare/backticked names, optional slash prefixes, and separators `、`, `,`, `，`, `→`, or `->`. One trailing parenthesized condition is preserved in the raw value. Invalid chains return diagnostics and an empty chain instead of partial names. Tasks without action prefixes remain in the document model, but are not recipe extraction candidates. Work-package text matches remain heuristic candidates, never verified identity bindings.

## Captain takeover display

A confirmed scoped takeover uses a current task status detail, for example:

```markdown
    - Status: 👨‍✈️ Captain takeover
```

Keep it while handoff receipt/readiness is pending, then replace it with the
receiving executor's actual status. This is a display convention under the
[coordination protocol](coordination.md#scoped-takeover-and-execution-handoff),
not a new checkbox/CLI state or an addition to the task first line. Guarded note
writes and human-content protections still apply.

## Canonical output and observations

New or changed skill annotations use four spaces and slash/backtick skill spans:

```markdown
    - 技能：`/example-skill`、`/another-skill`
```

Historical bare/optional-slash/backtick chains remain readable. Stages require no independent goal field; keep the overall goal in Overview, use meaningful titles/tasks/conditions, and retain historical human-authored goals unless explicitly removed. Working-directory groups may use pure backticked machine names; identity does not change when Captain moves.

Source/来源 and Acceptance/验收 are task details writable through protected notes. Acceptance entries are conjunctive. Offline link observations use reserved document-level comments under the [CLI contract](lb-cli.md#protected-task-details-and-offline-observations); no new task, Artifact or archive is necessary. The host owns business originals, formal products and temporary process material.

## Current lifecycle and close-out operations

The [operations contract](lifecycle-operations.md) defines the compact CLI-generated status, lifecycle transitions in existing skills, accessible-delivery responsibility, run event/closeout CLI, workflow provenance and main-branch lb-retro. It supersedes older statements that page status is never created or that lifecycle has no persisted state. Existing human text and gates remain protected; legacy migration is explicit. A lifecycle is not runtime state or execution authorization.

## Machine metadata

Reserve indented Task metadata comments for a short stable ID such as
`<!-- lb-task task-example -->`. A unified Run also keeps one original
task-text digest at the end of each readable Resolution child as described in
[Status and Links](#status-and-links). Store machine records under the
consumer-owned `lb/` directory as defined in [document state](document-state.md).
Keep human criteria and decisions readable and never place JSON task, dispatch
or agent dumps in Markdown.


## Canonical Task state

`[!]` means pause and stays visible but unscheduled. In a unified Run,
`- Resume: pending|active` records the prior state in Markdown. Legacy sidecar
layouts store it in `lb/` and require explicit `task migrate` for an inline
Resume before transition. Without a prior state the caller must explicitly
choose a destination. A nonempty
`- Blocker: reason` on `[ ]` or `[/]` means blocked without losing that underlying
marker. Pause retains the blocker; resume does not resolve it. Unknown checkbox
markers stay visible with diagnostics and are never selected as next work.

Hard dependencies require a done predecessor. Use `lb task depends` to manage
them for a Run. Older formats may have `- Depends: ID, ID` annotations. After the
Run switches to its dependency file, those annotations remain historical text.
Cancellation
uses `[-]` plus a readable Resolution with the original task-text digest in
unified Markdown. Legacy task records in `lb/` retain `as: cancelled`, task
digest, decision, note, actor and source. Task text changes invalidate either
form while task movement and LF/CRLF changes preserve applicability. Existing
`human-cancelled` provenance remains valid. Legacy not-applicable or unexplained
skips keep their original classification.

Explicit Task completion may go directly from pending/active to `[x]` after the
Captain checks the actual result. Notes and result references are optional and
proportionate. Runtime exit, message delivery and silence never complete Tasks.
