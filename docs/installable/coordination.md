# Coordination Contract

## Logbook and responsibility boundary

The Logbook expresses Admiral's goal as an Overview, ordered Stages and tasks. A task owns a result and applicable completion conditions; it is not a transcript of business operations. Concrete business records and verification methods belong to their host repository. Captain maintains current responsibilities, dependencies, blockers, delivery entries and shared progress from the current Logbook.

A work package assigns Sailor the current task reference, inputs, scope/permissions, result, applicable completion conditions and report-back entry. It can be a message or existing host record. It is not a second scheduling checklist and does not require a file per dispatch. Task, package and continuing agent session remain separate objects, as defined in the task/session/resource distinction.

## Human-facing Logbook locators

When a reply asks Admiral to confirm, decide, review or act on an existing
Logbook item, include its current line in `L50` form alongside the stage/task
name and the requested action. Use the same guidance for item-specific progress,
blockers and next steps when it helps the human find the relevant text. Identify
the Logbook path once; distinguish paths when referring to multiple files. A
clickable file/line link may accompany the visible `L50` label. For several nearby
items, use a useful range such as `L50–L58` rather than dumping every line.

Obtain physical source lines from the current file and
`log context LOG --no-link-content --json` where available. Reread after writes
with the same option before reporting final positions. Cite the task's
first line for task-level discussion, or the exact heading/annotation line when
that is what needs review. Lines are navigation hints, not durable task identity
or write authorization: retain task text/stage matching and CAS protections.
When context is unavailable, obtain line numbers with `nl -ba`, `rg -n` or an
equivalent numbered source read. Blank lines and hidden comments count; do not
derive physical positions from rendered text or an unnumbered excerpt.
When a file has not been saved or a position cannot be verified, give the known
path/heading/task and state that the line is unavailable; never invent one.
General capability/configuration answers need no Logbook locator, and adding a
locator does not create a new confirmation gate or require a Logbook edit.

## Roles, authorization and returns — US2

Admiral is the human owner of goals, major tradeoffs, authorization and applicable human gates. Captain coordinates the work with Admiral and maintains the route, dependencies/owners, authorized dispatch/monitoring, return alignment, progress and coordination handoff. Sailor explicitly accepts a self-contained work instruction and performs its implementation, investigation, testing or review without Logbook access; Captain checks completion and owns all Agent-side Logbook writes; scoped takeover below permits Captain to execute directly. Another Sailor may independently check a result when needed; this creates no separate acceptance role, default checker count or universal verification gate.

Plan confirmation is distinct from execution authorization. Existing authorization covers routine continuation, rework and recovery within its scope, without repeated per-step permission. A standalone status, formatting or read-only analysis request dispatches no business work. An ordinary status question during authorized execution does not revoke authorization: answer read-only, then continue. Explicit pause or read-only steering governs its stated scope. An explicit newer Admiral decision supersedes the conflicting older condition only within its scope; record that change in existing Thinking and preserve unrelated constraints.

An executor return (Sailor, or Captain during scoped takeover) identifies the current Logbook/Stage/task/package, current result/revision, applicable inputs/conditions, acceptance outcome (passed, failed, incomplete or unknown), delivery entry, remaining responsibilities and limitations. It can be a message or existing host record. Captain checks correspondence, evidence applicability and completion against the instruction. Sailor supplies scoped business observations/tests; additional implementation remains subject to the takeover protocol below. Delivery receipt, instruction acceptance and completion checking are distinct facts. A file, delivery link, bare done claim or runtime exit is insufficient. Changed inputs/task/result route concrete rechecking to Sailor within existing execution authorization; a status-only request cannot start that rechecking.

lb-update keeps reread (read-only default) and authorized refresh, with internal format/progress/close modes. It records current facts, applicable results and existing Task state while preserving the route. Only lb-plan changes Task membership or intended results, order, dependencies, planned responsibility/repositories, skill chains, goals, design dependencies or acceptance criteria. Explicit pause/resume, actual blockers, cancellation and reopening update an existing Task's state without selecting a different route. A blocked or paused Task supplies no authority to bypass dependencies or reassign work. For a request containing both route edits and progress updates, compose lb-plan first, read back the saved route and current token, then lb-update against the resulting conditions; existing explicit decisions need no repeated confirmation. Rereading an already-saved human route change acknowledges it without authorizing further edits.

Progress aligns applicable returns. Close reconciles goals, explicit human rulings, skipped/cancelled dispositions and open responsibilities. Judge the task against its own agreed result, not the success of every operation it observes. A diagnosis task can complete with a supported failure finding and recommendation while the release or repair remains failed or pending. A task requiring successful execution remains incomplete when that required outcome is missing, conflicting, failed, incomplete or unknown. If the intended result is ambiguous, retain the facts and clarify the affected completion decision; do not silently redefine the task. Human tasks remain subject to protected ownership: agents may record actual human work starting but do not complete, cancel or change the gate. All CLI writes retain the current `version_token` CAS protection.

Independent review, when required by a package, uses another Sailor and the same identified candidate. Candidate check rounds are finite and keep their used count across session switches and rework. No checker is manufactured for a task requiring no independent check; no resetting limits by splitting packages or changing tools. Human review/merge decisions remain distinct from Sailor acceptance and creation of a delivery entry.

Apply review allowances to their declared candidate/package and counted independent submissions. Aggregate across a route only when the human has explicitly defined that shared scope and counting policy; ordinary tests, documentation edits and environment visits do not automatically consume a review round. An explicit human adjustment changes the total, not consumed history; apply it without asking again and remove only the resolved budget blocker. It grants no new deployment or publishing permission.

For configuration-driven operations, align evidence of what actually took effect and its outcome with the task criteria and the tool's capabilities. For a pipeline this can include the effective configuration identity, required-task inclusion and terminal results; a local tool can instead supply a target/digest, exit status and applicable readback. Do not require a run ID or graph from a tool that has neither. A submitted setting or pipeline start alone proves no effective result; partial asset success cannot satisfy a task requiring the whole operation to succeed. Preserve actual side effects and unknowns. Recovery claims require a before-state or equivalent evidence supporting the stated recovery scope; without it, record recovery as unverified rather than accepting a broad filter or cleanup claim. Continue routine correction through the owning Sailor within existing execution authorization; update-only requests do not launch repairs.

## Design state and execution readiness

lb coordinates goals, Stages, Tasks, responsibility, dependencies, pending
decisions, delivery requirements and acceptance arrangements. Product and
technical design belong to the responsible parties in their own host workflows.
Even in a writable directory, lb does not open design bodies to assess them,
author or alter them, choose an approach, start a host design workflow, assign
execution implicitly, or mark a design delivery complete on its own. An explicit
design request belongs to the host workflow outside lb. Wait for its attributable
return before arranging dependent work.

Record the responsible party's deliverable pointer, applicable review or
confirmation status, reported constraints or gaps, and affected Tasks. A file's
presence or directory permission is insufficient evidence. When a required
design is missing, plan a design delivery Task with its expected return and
acceptance arrangements. Use an established owner or leave ownership pending
designation. Keep dependent Tasks waiting for the external conclusion. Missing
or unresolved design evidence still permits an authorized route draft or read-only
route review. Keep design prose in host records and coordination facts in the
Logbook and bound Thinking.

Before ordinary lb-push execution, check the responsible party's reported
readiness evidence for the current deliverable and affected scope. Required
reviews or confirmations must be applicable, and route confirmation, human
gates, preflight and independent execution authorization still apply. Reuse current
decisions with their sources. Missing, ambiguous or stale evidence leaves
dependent work waiting. When an external conclusion changes scope, interfaces
or acceptance, bring its scheduling effects to lb-plan under route-edit authority.

A real POC may run before overall design readiness. Propose an explicit Task
using the responsible party's reported question, bounded scope, dependencies,
criteria, evidence to return and stopping point. Present affected ordering and
dependencies for the route decision. Keep unapproved changes in an authorized
proposal record or the reply. To start, lb-push needs the authorized POC route,
applicable preflight, a clear reported basis for the bounded experiment and its
own execution authorization. On return, record the responsible party's judgment,
boundaries, evidence and reported impact. Apply authorized scheduling changes and
keep ordinary implementation waiting for its own readiness and authorization.

lb-preflight checks the responsible party's reported design pointer, version or
digest when supplied, conclusion and scope. It does not read, extract from or
hash design artifacts or repeat design verification. Applicable non-design
inputs, current configuration and authorization evidence retain their readiness
and integrity checks. A green check establishes only its observed scope. A
design dependency uses the existing route and evidence model.

## Scoped takeover and execution handoff

Sailor implements work in the target repository by default. Captain coordinates,
reads and verifies within scope, records observations, and assigns authorized
repairs to the owning Sailor. A writable directory, a request to inspect, review
or advance, and a failed or blocked check give Captain no business write
authority. For direction-setting problems, coupled investigations or repeated
failed repairs, coordinate recovery, transfer or reassignment. Only an explicit
Admiral instruction activates [lb-takeover](../../skills/lb-takeover/SKILL.md).
Apply an instruction already given without asking again. Takeover remains subject
to actual execution, repository, model/provider, Git and publication permissions.

Within the existing authorization, Captain checks progress and returned
deliveries, schedules work, and coordinates with the responsible Sailor.
These routine duties require no per-operation signature or takeover. Use the
current Run, Task and assignment evidence, and apply the route, readiness,
ownership and delivery guards before any new dispatch. Keep management inside
the authorized repository and current responsibilities. If ownership or
authority has been withdrawn, follow the current ownership and recovery record.

Captain checks Task authority and host permissions before doing the Sailor's
business work directly. Single-repository work stays with its Sailor unless a
Task-specific Admiral grant applies.
An authorized indivisible joint operation may be routed to Captain, including a
joint read whose assertion requires a shared observation. Keep repository access,
the actual operation's permission and the single-writer boundary in force.
See [Task execution authority](domain-commands.md#task-execution-authority).

Explicit Admiral takeover/handoff instructions also select the
mode. The switch itself needs no repeated approval and grants no additional
execution, repository, model/provider, Git or publication permissions. Host rules
that forbid direct execution still apply.

Explicit Admiral `Captain takeover` makes the current main Agent the executor for
the entire currently authorized advancement, including later lb-push tasks, and
overrides earlier delegation and parallel approvals. Only an explicit human
instruction narrows it to one task. Task completion, an Agent-chosen exit, skill
or repository changes and interruption recovery do not release it.

Until Admiral permits dispatch again or a previously authorized handback condition
is met, do not create, resume or prompt any other executor for this advancement:
Herdr tabs/panes, existing sessions, sub-agents, model-backed helpers, testers and
reviewers alike. Continue only the Tasks and operations for which Captain has authority. Leave a required
independent review pending and report the conflict; Captain self-tests do not
satisfy it. Work outside this advancement need not stop; reconcile conflicting
ownership without killing operations or discarding changes. A release covers only
the scope Admiral names.

Captain remains coordinator and becomes its direct executor, with a stated reason,
allowed operations and observable exit condition. Recover the current candidate,
uncommitted changes, prior attempts, active operations and outstanding checks.
Verify affected Sailors have paused/relinquished conflicting writes at a safe
boundary before Captain writes or repeats operations. Unknown ownership leaves
that step pending; never kill an external operation merely to obtain ownership.
Unaffected authorized work may continue. Captain personally investigates, edits,
experiments and self-tests within scope without delegating that problem to another
agent or a model-backed helper. Preserve host isolation, browser ownership and
model/data boundaries. Reuse the verified execution worktree when safe; takeover
does not permit business writes in an unisolated coordination checkout.

Takeover changes execution responsibility, not the main Agent's identity or model.
Repeating takeover for an already-owned scope is idempotent: reconcile actual
operations and resume from the existing checkpoint without self-pause, another
transfer, counter resets or replayed side effects. Missing model metadata alone
is not a gate. Explicit host model/data restrictions still apply to each actual
operation; a concrete capability gap blocks only that operation. A skill cannot
switch models by declaration; do not substitute a stronger sub-agent.

Treat older automatic takeover records as history and reconcile their observed
ownership, outstanding operations and audit trail. Use
[lb-handback](../../skills/lb-handback/SKILL.md) with applicable release
authorization to settle their transfer. Start further Captain business work only
under current authority. During explicit takeover, close out each task and
continue personally until the authorized endpoint or release. Recover reported design decisions and pointers, exact
candidate/worktree and uncommitted state, performed checks/outcomes, failed
approaches, remaining work, permissions, review counts and human gates in existing
Thinking or existing host coordination records. lb CLI hosts record takeover instructions and ownership
observations in [project execution JSON](lb-cli.md#execution-state-in-project-json);
Thinking keeps reasoning and results. Non-CLI hosts use an equivalent protected
checkpoint. Record verified ownership and the protected task status before business
work; matching records need no rewrite. After interruption reread them and actual
runtime/disk state. Missing or conflicting ownership is not inferred from an old summary. Apply the existing allowance’s counted events to any real independent submission
during handoff; a mode transition or receipt-only control test alone creates no
additional review consumption. Mode switches preserve task identity, run and
review counters; they do not complete a task or reset a failed first outcome.

Execution handback never transfers the Captain role. The current session remains
Captain and retains coordination, monitoring, report-back acceptance and Admiral
communication after Sailor receives execution. A completed task's marker does not
release the advancement-wide restriction. Respect the original endpoint;
a receipt-only endpoint ends this invocation, not Captain responsibility.

Handback reuses the requested/original Sailor when present and suitable; a paused
or not-ready executor is resumed, not recreated. Creation or replacement requires
permission and a concrete reason reuse is unavailable. Send the current
package and verify actual receipt and execution/monitoring readiness before
transferring execution ownership. Until then Captain retains the open handoff
responsibility and does not concurrently modify the transferred candidate.
Reuse a verified receipt on retry; reconcile partial operations rather than
resending blindly. After receipt and monitor verification, write the actual
recipient, evidence and remaining duties into the checkpoint, read it back and
reconcile task status, even at a receipt-only endpoint. A new executor
requires existing runtime/model/isolation permissions. Without execution
authorization, save a prepared handoff with read-only runtime inspection only—no
pause, binding change or dispatch; if no executable work
remains, reconcile results and return to coordination without sending a result
announcement/empty package or pausing/rebinding runtime. An open human review
gate alone is not remaining Sailor work. This execution handoff is distinct from cross-machine transfer
of Captain coordination and from final human delivery.

For a confirmed active takeover, maintain one task detail such as
`Status: 👨‍✈️ Captain takeover` (localized labels follow the
host's existing field language). Add it only after verified execution ownership.
During handoff awaiting receipt/readiness retain the marker with a short pending
handoff fact; after transfer replace that same detail with the current Sailor
status without the marker. Preserve unrelated human/status text and all first-line
task wording. Use `task note --kind 状态` (or `Status`) with fresh context token,
dry-run/readback and `--replace-line` for the existing matching status line.
Do not delete/rewrite the task or append competing current statuses. The emoji is
a display cue, never a parsed state, owner identity, authorization or independent
acceptance claim. Read-only entry points report it without changing files.

A takeover request restricts delegation immediately; the `👨‍✈️` prefix starts only
after safe execution ownership is verified. Ownership checks, pause requests and a
received Sailor return do not activate it. While takeover is active, prefix every
user-facing progress update and final reply, including during pending handback,
and recover this state from the checkpoint after interruption. Explicit takeover
keeps the prefix across tasks; unknown or conflicting ownership drops the prefix
but keeps the restriction. Stop when the advancement ends or an authorized release
is reconciled. The marker reports ownership; it grants no authority.

Captain's direct result uses the same task/result/conditions/outcome/limitations
fields as a Sailor return and records Captain as the executor. Self-checks may
support completion where the agreed criteria permit; they never count as an
independent review. Required independent review remains a Sailor task on the same
candidate after handoff. Status/update/preflight entry points may read these
records but cannot start takeover, repair or handoff dispatch. Design changes,
bounded POC authorization and human gates remain under their existing rules.

## Captain-mediated Admiral–Sailor dialogue

Admiral and Sailor may converse directly when Captain permits the dialogue and opens a usable interaction window tied to the owning Sailor and current package. Captain identifies its purpose, scope and entry, verifies the actual recipient and preserves human focus, unsent input and model/data boundaries. A window may expose the existing Sailor session; do not launch a duplicate executor merely to provide a conversation surface. If the runtime lacks a supported entry or recoverable dialogue, report the gap instead of claiming the window is ready.

Captain retains coordination responsibility. Avoid competing task submissions while Admiral is using the entry; reconcile affected work before continuing it under changed instructions. Direct dialogue does not by itself authorize broader work, confirm acceptance or complete a human task. An explicit Admiral ruling made there remains authoritative within its scope; Captain's mediation must not discard or require repetition of that ruling.

After the dialogue, Captain retrieves attributable submitted content and conclusions, separating Admiral decisions, Sailor proposals/observations and unresolved questions. A Sailor summary alone is not proof of a new human authorization. Preserve useful content or a durable source reference in existing host records, record concise conclusions in Thinking, and update authorized coordination facts in the Logbook and work package. Refer design changes to the responsible party and wait for its reported conclusion. Briefly report the recovered decisions, open points and next action, and verify the owning Sailor has the current instructions before affected execution continues. Missing or ambiguous content remains an explicit gap; leave dependent work pending rather than inventing consent. Recover the dialogue before closing its entry; no mandatory transcript archive is introduced.

## Authorized Git changes

These rules apply only to an already authorized commit/history operation; they grant no commit, push or history-rewrite permission. In normal mode business delivery commits belong to Sailor and Captain performs only authorized coordination-state handoff operations. Scoped takeover changes the executor, not the requirement for explicit Git authorization.

Git commit discipline for authorized agents: when working in the same repository as a human, always commit with `git commit -- <explicit path>` (pathspec) and self-check with `show --stat` afterwards to confirm no one else's files slipped in; committing without a pathspec sweeps up the human's staged in-flight content. The reverse trap is just as real: when the same file mixes in uncommitted lines from the owner, a pathspec commit takes the entire **working tree** version, dragging the owner's lines into the commit and afterwards writing back over the manually staged index. When you need to commit only your own lines, do index surgery: `git hash-object -w <sanitized content>` plus `git update-index --cacheinfo 100644 <blob> <path>` to stage precisely, then run `git commit` **without a pathspec** so the commit tree comes only from the index; afterwards use `git status` to confirm the owner's lines are still in the working tree. Before and after rewriting or repairing local history, `fetch` first and check the remote state of the target branch; never assert from session memory that "the remote doesn't have this branch / it was never pushed" — the remote may already have a same-name branch or a push made in the meantime, and missing it causes divergence.

## Parallel discovery — US2

At initial route reading, after each acceptance return and when waiting/blocked, Captain inspects actual input/output dependencies, human rulings, Sailor owners, mutable files and shared browser/service resources within the current route. Different repositories, worktrees or titles alone prove no independence.

Output one specific batch proposal with result/owner per package, input snapshot, read/write/resource isolation, convergence point and authorization status; or name the actual conflict/dependency. Already authorized batches proceed without repeated approval. Unapproved batches remain proposals while unaffected authorized work continues. No task splitting, reordering, scope expansion or human-gate bypass follows merely from discovering an opportunity. Passable human waiting requires the confirmed plan's explicit exception, independence and actual execution authorization. Scheduling preserves each package's compliant model/data boundary, isolation, visible monitoring and applicable acceptance return.

## Remote execution and Captain-managed handoff — US3

Cross-machine Sailor execution keeps the original Captain/Logbook scheduling responsibility. A package targets the named execution machine, approved directory and actual workspace/session, receives an actual Sailor acknowledgement and returns the current result to the original route. Captain performs dispatch/observation; business implementation and acceptance remain Sailor responsibilities.

Coordination handoff instead transfers current coordinating state and necessary results to a destination Captain main session. Captain directly manages authorized coordination operations rather than creating a business package for them. The [runtime adapter](../../skills/lb-push/references/execution.md) specifies separate locators, receipt, monitoring, session reuse and partial states for these two flows.

For handoff, record named source/destination machines, approved directories, matching workspace name and each end's actual workspace ID, coordination/result scope, permitted commit/push/ref operations and the endpoint. Then:

1. Compare both ends' refs, candidate identities, working/index changes, reliable rulings and outstanding packages.
2. Protect uncommitted work without reset/overwrite; synchronize/retrieve only authorized branches/state/results. Do not push main, publish or upgrade environments by implication.
3. Preserve reliable human rulings even when the destination copy is old. Ask Sailor to assess result applicability after subsequent input changes; missing rulings remain unknown.
4. Prepare the same named workspace using the destination's own actual locator. Execution/monitor entries explicitly use registered cwd. An inherited unrelated root entry stays unused and closes only after safe non-use/no-input/no-activity confirmation.
5. Verify the receiving Captain's actual main session obtained the current handoff and reread location; record its current gate and open responsibilities. Resource creation, matching names or a side-session/tool delivery receipt alone do not complete the handoff.

This is an authorized coordination exception, not permission for Captain to perform business setup/content production or access undeclared machines/directories. Existing authorization covers routine steps only; broader goals, machines, directories and operations still require Admiral's decision. Preserve reliable human rulings and pending gates during either flow.

## Human delivery/readiness — US4

Sailor checks the complete changed-file inventory before commit and again at handoff against host layout, content, required bindings and indexes (including Article/Prompt/Thinking/Source where relevant), and includes the outcome in the delivery return. A successful parse/build does not establish host conformity; missing checks leave delivery incomplete.

Distinguish original business sources, formal deliverables and local process material by purpose and host ownership. Renaming a confirmation sheet, per-round decision sheet, execution log or validation output does not make it a formal source. Authorized untracking must preserve human annotations and recovery pointers and check local ignore behavior; it grants no permission to delete local files. The host governs retention and cleanup.

When the confirmed delivery requires a PR, Captain aligns that return and reads control facts: actual current PR/head/accessibility and recipient entry. Local-only results, an old PR or an active prohibition are not a ready merge gate. PR creation belongs to Sailor when authorized; merge/human approval remains a distinct Admiral decision. Preparing a PR does not authorize main-branch pushing, merge or unrelated changes.

For explicit branch-only delivery, Captain aligns the actual branch/ref/candidate and usable review entry against the Sailor return. Uncommitted working-tree changes must be identified separately from branch HEAD. This choice creates no PR requirement or commit/push/merge permission; an existing PR-required gate changes only through an explicit Admiral ruling.

For either delivery mode, hand over the exact verified destination. Resolve a local entry against its known repository/workspace root with a read-only filesystem operation; use the returned path rather than reconstructing directory names in prose. Use the service-returned URL for a PR. Check the literal link destination intended for the final response against the current candidate, including after any path or URL conversion; having read the original relative file does not verify a newly constructed absolute link. Copy that checked destination into the handoff unchanged. An inaccessible or mismatched destination leaves the handoff incomplete; this entry check is a control fact, not business acceptance.

For authorized terminal review, Captain coordinates/opens the host review entry and reads back its first usable view. Sailor queries actual editor/Markview state before layout and checks content/rendered structure. Captain must not independently compare candidate content, recount tables/headers or recompute rendered budgets while calling it return alignment; correspondence uses current identity and the applicable Sailor checks/outcomes. Protect focus, unsaved buffers and unsent text; use an independent safe preview or report the gap when the current buffer cannot be checked safely.

Table sections use actual rendered window width/height, including sidebars, number/sign/fold columns, borders, padding, CJK/emoji and continuation rows. Split by semantic or contiguous-numbered ranges, repeat full headers and preserve all candidates/quotations/order/answers. Each table/correction section has nearby scoped feedback and clear heading spacing. Existing work-package defects are repaired before a corrected return; reporting framework feedback alone is not repair or acceptance.

## Metrics and durable records — US7

Requested run lifecycle, human-interaction and first-acceptance facts live in the Logbook's existing bound Thinking using the run-event rules below. Captain records coordination facts and reports scoped elapsed time, interactions and first-pass success at 🎉. Sailor returns applicable first acceptance and subsequent defect corrections. Resuming a session preserves the run and counts; cancelled/pending work, insufficient history and zero denominators cannot become fabricated success.

Source, result, handoff and recovery entries preserve the host's existing record ownership. The Logbook is not a default archive of raw outputs, temporary process sheets or detailed business validation. No framework evidence index or mandatory parallel record system is introduced by the return or metrics protocols.

## Host integration

Resolve host tools/skills actually available for runtime, review, document binding and business delivery. The host owns its AGENTS/config/Logbook and no new obligations are silently injected during install. No inferred Herdr/Markview commands, profile takeover, hidden monitor substitute, implicit record migration or auto-install is introduced. Missing required capabilities are readiness gaps. Model/deployment, isolation, visible monitoring, bounded checks and authorization invariants remain from existing host rules.

## Run event and close-out metrics

### Storage and helper

Use the current logbook's uniquely bound Thinking via the host document adapter. A unified Run stores events in `lb/<name>.json` under `run_events` for that companion. Legacy runs use the Thinking document's sidecar section. Keep Thinking prose readable. Follow the [document state contract](document-state.md). Record only needed events; do not archive original observations to substantiate every event.

Read-only helper:

```sh
python3 .lbkit/skills/lb-push/scripts/run-metrics.py   --root HOST_ROOT --thinking THINKING_RELATIVE_PATH   --run-id RUN_ID --scope logbook
```

For a Stage, --scope carries the exact Stage title. The helper resolves the Thinking path within approved --root, reads that document and its `lb/` state section and emits JSON to stdout. It does not infer bindings, scan transcripts, install tools, fetch networks, write/correct events or create any files. No usable event history returns unknown values with explicit coverage instead of fabricated totals. Bad arguments/events fail with exit 2; path/read failure with exit 3; valid complete/partial/unknown metrics return exit 0.

### Event fields

Every event has stable run_id, event_id, type, scope, at (timezone-qualified ISO 8601 or null) and origin/reference. scope is logbook or an exact Stage title. Optional fields are package_id, human_turn_id, interval_id, category, outcome, first_pass, corrects, reason and coverage (complete/partial/unknown). Missing data is represented explicitly, not as zero or a guessed timestamp.

| Event type | Additional fields / meaning |
| --- | --- |
| run_start / run_end / run_resume | Continuous run lifecycle; resume does not reset counts or change start |
| scope_start / scope_end | Stage reporting endpoints; logbook uses run endpoints |
| wait_start / wait_end | Same interval_id; planned human waiting |
| interruption_start / interruption_end | Same interval_id; outage/forced interruption |
| human_turn | Stable human_turn_id; one mutually exclusive gate/additional/recovery category |
| package_first_outcome | Stable package_id; passed/failed/incomplete/unknown and first_pass when known |
| package_correction | corrects an existing first-outcome event; reason and effective first_pass/outcome |

At equal event_id an identical replay is deduplicated; differing content is a conflict reported rather than summed. Invalid/cyclic corrections or duplicate initial outcomes for a package are errors/unknowns, not silently chosen successes. A correction of a delivery defect cannot erase task rework and regain first-pass success solely because a later candidate passes.

Each measured scope supplies truthful history coverage. A helper cannot prove that unrecorded events never occurred; partial/unknown coverage limits the reported total. Missing timestamps do not imply zero-duration events. Stage-scoped summaries include events attributed to that scope and intervals clipped to its endpoints; run-wide totals deduplicate event/turn/package identities across scopes.

### Elapsed time

Total wall elapsed = scope_end − scope_start (or run_end − run_start for logbook). Future/inverted endpoints and missing boundaries are unavailable or invalid, not negative/zero totals. Open runs are not reported as completed 🎉 totals.

Report known waiting duration and known interruption duration separately. Also compute the union of all clipped waiting/interruption intervals to avoid double counting overlaps. Remainder = wall elapsed − interval union only when both endpoints and interval coverage are sufficient. It is remaining wall time, not CPU/agent compute time. An open interval or missing pairing makes the affected total unknown, with known intervals optionally shown as a labelled lower bound.

### Human interactions

Count distinct submitted human turns affecting this run, not individual answers, tool calls, agent-to-agent messages or skill switches. Categories are planned gate decisions, additional clarification/direction and connection-only disconnection/resumption. A turn containing a planned decision is a gate; connection-only continuation is recovery; other task-affecting turns are additional. Retain secondary detail without double counting. Unknown identities/history yield scoped known counts plus unknown total where appropriate.

### First-pass success

Denominator = packages with an initial applicable acceptance outcome; pending/unexamined and cancelled-before-first-acceptance packages are excluded. Numerator = those passing that initial acceptance without task rework, after applying explicit corrections. An initial incomplete/unknown acceptance outcome is not a pass; distinguish never examined packages from examined packages with unresolved findings.

A later human-reported delivery defect supplies a package_correction linked to the original outcome, removing its erroneous first-pass classification. Later success after rework does not improve the initial-pass numerator. This metric neither creates a mandatory independent checker nor completes a human gate. Zero denominator produces unavailable rate; insufficient historical coverage prevents a fabricated whole-run percentage.

### 🎉 output

Captain reports exact Stage/logbook scope, total elapsed (and wait/interruption/union breakdown), distinct human turns by category and first-pass numerator/denominator/percentage, or explicit unknown/no-calculable-data values. Link to the bound Thinking entry, not a newly created report. An applicable human gate or unfinished responsibility remains visible; metrics never turn cancellation or cleanup into successful delivery.

## Current lifecycle and close-out operations

The [operations contract](lifecycle-operations.md) defines the compact CLI-generated status, lifecycle transitions in existing skills, accessible-delivery responsibility, run event/closeout CLI, workflow provenance and main-branch lb-retro. It supersedes older statements that page status is never created or that lifecycle has no persisted state. Existing human text and gates remain protected; legacy migration is explicit. A lifecycle is not runtime state or execution authorization.

### Captain guidance handoff

An explicit [guidance handoff](../../skills/lb-guidance-handoff/SKILL.md)
opens a local Herdr tab and initializes a Sailor for direct operator guidance.
The invocation ends when the operator can start the conversation. Resume routine
coordination using the current Task and Sailor evidence when the operator
returns. The current guidance seat creates no signed hold.

Legacy signed handoff records retain their Captain advancement hold and
[return and recovery procedure](lb-cli.md#legacy-signed-guidance-records).
Existing execution handback retains its distinct release and delegation contract.

## Coordinating one Run

Captain uses the [coordination commands](lb-cli.md#coordination-command-index)
to inspect one Logbook. Runtime messages stay in the original session. Send
Sailor a self-contained package and receive results or blockers through the
runtime. Captain verifies the original binding, scope, evidence and current
acceptance criteria before recording a return. A handoff or return alone
cannot complete a Task.

1. Read `log recovery` before resuming. Reuse a matching listener. Reconcile
   unknown sends and answers against their original IDs. Never change an ID
   to bypass an uncertain effect.
2. Use `log preflight-diff` for the selected actor and action. Recheck changed
   inputs and retain the source of reusable evidence. An offline pass cannot
   establish live identity.
3. Supply a current, sourced inventory for candidates and in-flight work to
   `log schedule`. A prerequisite needs acceptance. Human gates require a
   recorded decision. Verify parallel authorization separately. Check shared
   paths, exclusive services and seats across the proposed batch.
4. Use `task dispatch-check` to resume preparation. Guidance permits identity
   review only. Check protected launch, wrapper, Seatbelt, neutral Codex turn
   and host identity on the trusted path when applicable. Before every new
   send refresh authority, resources and capacity, rerun scheduling with
   authorized live checks and require the Task in `selected`. A preview
   reserves nothing. Allocation and transport keep their own locked checks.
5. Read `task result-status` after a return. Register the verified origin once
   and adjudicate completion separately. Inspect `task ownership` for handback.
   Receipt, execution readiness, monitoring readiness and recipient ownership
   must cover the same transfer. Keep Captain coordination and other scopes
   intact. Only the authoritative record and operation guards admit execution.

A coordinator change invalidates prior preparation. Reread the current term,
binding and relevant version before proceeding. Keep the transport fence
through receipt. No query expands the allowed host request actions.
