# Domain commands and lifecycle ownership

The CLI performs atomic operations. Skills decide whether an operation is authorized,
select its evidence, and sequence operations. A command never launches a skill, advances
the next task, or equates runtime success with acceptance.

| Object | Canonical commands | Lifecycle and authority |
| --- | --- | --- |
| Logbook | `log list/context/check/state/state-set/sync/create/report` | draft → ready → active; pause/resume, completion or termination are explicit decisions |
| Stage | `log state/sync` | derived from its checklist; no independent writable lifecycle |
| Task | `task identify/show/start/complete/pause/resume/block/unblock/cancel/reopen/migrate` | pending/active → done; pause and blockers exclude scheduling; cancellation does not satisfy dependencies |
| Dispatch | `dispatch create/list/show/set-status/attempt` | prepared → sent → acknowledged → returned → closed; cancellation requires no running attempt |
| Attempt | `dispatch attempt` | started → finished, failed or interrupted; a retry gets a new ID |
| Execution facts | `log execution context/record` | caller-attributed instructions/observations; derived delegation policy, not runtime orchestration |
| Agent | `agent bind/inspect/send/close` | saved binding is a claim; live state comes from the selected runtime |
| Herdr session | `agent herdr open/close-session` | backend-specific resource lifecycle; creation is not Sailor acceptance or Task progress |
| Workflow | `workflow list/show/check/create/update/set-status/diff` | draft → available → deprecated → retired; retired must reopen to draft |
| Skill | `skill list/show/check/usage/record-usage` | definition, readiness and usage are separate facts |
| Feedback | `feedback scan/show/record/update` | disposition, implementation, verification and adoption stay separate |
| Configuration | `config show/check/resolve/update`, `config agent ...`, `config recipe ...` | agents and recipes: draft → available → deprecated → retired; retired must reopen to draft |
| Toolkit | `lbkit doctor`, `lbkit adapter list/check herdr` | read-only diagnostics; `lbkit install` owns installation |

## Tokens and command boundaries

Unified Run document edits omit `--expect-version` and require explicit
`log sync-state LOG` after the edit batch. Legacy Task document mutations use
the current Logbook token via `--expect-version TOKEN`. Dispatch, agent binding and usage mutations use the explicitly resolved
`--thinking FILE` token. Preview with `--dry-run --json`, inspect the diff, then write.
CAS covers the document and its sidecar state. The recovery journal protects paired
Markdown/state writes; separate commands and runtime effects are not transactional.
Skills reread the current Logbook before acting on Thinking records.

The public root has eight groups: log, task, dispatch, agent, workflow, skill,
feedback, config, plus the thin native `herdr` proxy command. Herdr lifecycle
operations live under `agent herdr`; the former `agent open/close-session` paths
are removed without aliases. Sailor is an execution role, independent of the
collaboration adapter selected by the Skill. Tab/pane placement and display names
are Herdr concerns. Old command paths and option aliases are removed, not forwarded or hidden.
`config recipe` maintains work-type recipes in `lbkit-skills.yaml` through guarded atomic commands; `config agent`
defines launchable agents, while `agent` binds and controls live sessions. `skill extract` reads planned annotations,
and `skill history` reads authorized session records. These differ from `skill usage`,
which contains task-attributed outcomes. `log events record` records events; report
views live only under `log report`. Instance creation lives only under `log create`.

Task identities are registered explicitly; existing Markdown is never bulk-rewritten.
Once identified, use semantic task actions rather than checkbox/structural editing.
Historical completed items retain unknown evidence. Preserving human-owned document
bytes is independent of command compatibility.

Human-owned Task state changes require explicit human confirmation and
`--confirmed` on the state command; pending-to-active remains allowed without it.
Use semantic actions for identified tasks and `task update` only for unidentified
checkboxes. The flag preserves CAS, dependency, migration and transition guards;
it grants no permission to clear a preflight gate or change task ownership.
For separately human-approved content, `task note/artifact/rewrite --confirmed`
permits bounded edits: note replacement still matches exact line/kind; rewrite
requires an unfinished task and preserves identity, ownership and repository scope.

## Task and dispatch example

For a unified Run with authorized Task document edits:

```sh
lb task identify LOG --stage 'Stage 01 Build' --task 'Build @core' --task-id build
lb task start LOG build --basis 'Receipt observed'
lb task complete LOG build --basis 'Captain checked the agreed result'
lb log sync-state LOG
```

Check that the candidate and its evidence match the current Task and acceptance
conditions in either mode. In a unified Run, add or update the artifact reference
in Markdown, run `log sync-state LOG`, then register the exact ref with
`task result-source` using the current execution token and the applicable
same-Task binding or attributed source. For an authorized completion, use
`task complete` with an evidence basis and `--confirmed` where required, then
refresh the projection again. The unified CLI refuses `task record-result` and
`task accept`.

Legacy Tasks may use `task record-result` followed by
`task accept --candidate ID` when their acceptance workflow requires a
candidate submission. Both legacy writes require the current Logbook token via
`--expect-version TOKEN`. The result input is
`{"candidate":"candidate-a","evidence":["report reference"]}`. Submission pins
Task text and acceptance, source and skill annotations. Changed criteria
invalidate the submission, and acceptance requires the exact submitted candidate.
The CLI records the supplied evidence references with caller attribution.
Starting a human-owned Task requires actual human activity. Completion requires
explicit human confirmation. Task IDs live in indented metadata below the item.
Move that metadata with the item to preserve its identity.

A dispatch input JSON requires string fields `id`, `task_id`, `owner`, `scope`,
`exclusions`, `inputs`, `completion`, `escalation`. Create with
`lb dispatch create LOG --thinking THINKING --input-file FILE --expect-version TOKEN`.
Record each observed state using `set-status LOG ID --status STATUS --basis BASIS`,
and attempts using `attempt LOG ID ATTEMPT --status STATUS --basis BASIS`, with the same
Thinking/token options. Each command changes only Thinking. Returned/closed does not
accept the task. While paused, recording interruption and return remains possible;
starting or sending new work is refused. Cancellation records a decision; it does not
stop a process. Completion and session cleanup remain separate responsibilities.

## Runtime and skill inputs

`agent bind LOG ID` uses Thinking/token/input-file options. Its JSON requires
`machine`, `workspace_id`, `tab_id`, `pane_id`, `agent_id`, `session_id`, `observed_at`,
`basis`. Use full runtime handles. `agent inspect LOG ID --thinking THINKING --live`
reads the recipient and returns an observation token. Send/close additionally require
`--expected-session`, `--expected-observation` and Thinking token. Close also requires
`--basis`; send reads `--message-file FILE`, `--operation-id` and
`--expect-execution-version`, and journals its intent in the
[execution record](lb-cli.md#execution-state-in-project-json) before transport.
Preview does live reads but no control. A transport receipt is not an acknowledgement.
Reconcile unknown delivery before a new attempt; there is no automatic retry.
The runtime must expose a stable session identity: Herdr native `agent_session`
references need `kind: id`, a nonempty value and the matching agent kind. Conflicting
or path references refuse controls; pane identity cannot replace session identity.

lbkit owns adapter parsing, binding validation and guarded transport. It does not
install or repair runtime software, hooks, trust settings, launch configuration or
connectivity; a request to test or fix lbkit does not authorize that. Report an
unavailable external capability and continue independent authorized work.
Inspection and control are separate calls, not a transactional runtime compare-and-swap.

`skill check NAME --command EXECUTABLE` only checks executable discovery. It reports
authentication and full readiness as unknown. It never executes configured shell code.
Definitions come only from the selected `--root`, using the same lookup as
`skill show`. A project-root selection never scans its ancestors. A host-root
selection does not substitute a same-named definition in a nested project.
Usage JSON requires `id`, `task_id`, `skill`, `state`, `outcome`, `basis` and `at`
(an ISO timestamp). States distinguish declared plans, explicit not-used,
invoked calls and observed outcomes. Only observed permits effective, ineffective
or failed outcomes. Use unknown when effectiveness is unverified.

`skill record-usage LOG --thinking THINKING --input-file FILE --expect-version TOKEN`
takes one object with exactly those seven fields. Prepare each supplied return
inside the approved root, preview and save with the current Thinking token,
then read back `skill usage`. Extract tokens from JSON programmatically and use
the successful write token for the next record. Captain aligns returns in
lb-update. lb-retro reads and consolidates them without modifying project usage.

Unified Runs store an optional `skill_usage` stream keyed by project-relative
Thinking path and return ID. Native records and usage views use the Run's
project-relative `log_path` regardless of the caller's root. Migrated records
retain their original root-relative paths on disk. The first native record pins
the `definition_path` relative to the selected root and the `definition_digest`
returned by lookup. Later updates and retries retain both without resolving
a replacement definition. Old records without a saved path keep that source
unknown. Legacy layouts retain their existing fields and protected writer.

Apply locks and rereads the Run, validates the binding, Task and Thinking token,
and returns a refreshed token. Unified Run previews check the token without
locking or publishing and show only the selected usage stream. Identical retries
do not duplicate records. Declarations may advance to calls and then evidenced
outcomes. Explicit non-use cannot become a call under the same ID, and calls
cannot become non-use. An observed explicit
result cannot be overwritten. Conflicting same-state retries cannot replace
attribution or evidence. Use a distinct return ID referencing the original in
basis for corrections or supplemental evidence. Retained legacy entries are
read-only and conflicting copies refuse. Sync preserves the stream and history.

Older strict readers reject this optional Run field. Align all readers and
writers before the first usage write. No format version changes or implicit
migrations occur.

Attribution is caller-reported and is not authenticated by the CLI. Keep actual
executor, invocation, definition source and verification references in `basis`.
A declaration or submitted dispatch does not prove invocation. A call without
verified effect remains unknown. Empty records mean unknown coverage, never 0%
adoption. Report missing returns and missing evidence separately. Backfill only
authorized evidence through `skill record-usage`, then read back `skill usage`.
Never scan private history automatically or invent historical calls.

## Workflow and delivery

New templates start in draft. After semantic review, explicitly set available using
`workflow set-status NAME --status available --basis BASIS --expect-version TOKEN`.
Only available and legacy unknown templates may instantiate. Retired templates may be
read and compared but cannot create runs. Existing runs pin their original digest.
`log create OUTPUT --from-workflow NAME --input-file FILE --expect-version TOKEN`
previews/creates one instance; document adapter bindings remain a separate skill step.
English template markers are `Run-instance template`, `Established rulings`, `Slot 1/2/3`,
`Title:` and `Working directories:`; legacy Chinese markers remain parser constants.

`log links record-check` stores an attributed observation; `log links audit` reconciles
required delivery entries. Neither performs remote authentication. `log report --view
closeout|metrics` composes recorded facts without accepting, cleaning up, or publishing.
Toolkit config checks cover YAML structure and core declarations, not full policy,
authentication, provenance or permission validation. No diagnostic performs repair.

## Record storage

All machine records use [document state](document-state.md), including task,
dispatch and agent records, stored in the mind's `lb/<name>.md.json`. Thinking
and Logbook tokens each cover their own Markdown and state section. Only stable task IDs remain as
comments. Skill fallback on CLI failure preserves the same identity, human-gate
and concurrency rules while continuing safe authorized work and notifying users.

## Task execution authority

Use `lb task executor LOG TASK --json` to inspect a stable Task ID. Bare
`@orchard` responsibility markers designate repositories. References in a link,
code span, or Source annotation do not expand the scope. A single repository
routes to Sailor. A human item routes to Admiral. Work without a unique default
requires an explicit scope.

`lb task execution-check LOG TASK --actor captain --operation edit --json`
judges a current local managed caller. Use repeatable `--repo` options to narrow
an operation's repository targets. Supported operations are read, edit, test,
deploy, push, review and decide. Omitting the operation requests a role-level
decision. A check grants no repository access. For routine management of an assigned
single-repository Sailor Task, use
`lb task execution-check LOG TASK --actor captain --operation read --management-read --json`
to check an existing Run coordinator record. The flag requires exactly the
Captain actor and read operation. Other combinations return `INVALID_REQUEST`
with exit 2. Plain `--operation read` checks business execution authority
under the existing Task grants and scope rules. A business read grant cannot
satisfy the explicit management check. The CLI verifies the current coordinator's
live machine, server, workspace, tab, pane and native session and uses the
current Task repository and Sailor assignment. This decision covers progress
and recorded delivery inspection and reports `decision.basis` as
`current_run_coordinator`. It requires no new signature, claim or takeover. Routine progress and delivery
queries can be run directly without either authority check.
An expired or revoked read grant for the same session and repository blocks
that default. Existing signed execution grants retain their meaning.

For missing coordinator or assignment evidence, verify the current ownership
and assignment using the existing Run and readable status reports. Do not
claim the Run solely to inspect progress. If takeover restricts delegation,
inspect `task ownership` and resolve the existing ownership or release path.
A Captain who lacks execution authority during a retained takeover needs an
Admiral decision, such as an explicit release. Do not assign a replacement
Sailor as a fallback.

The response includes schema
version 1, responsibility, executor basis, assignment and binding, Captain
eligibility, histories and an operation or role decision. Binding readback in
the query is saved evidence. The Sailor check matches the verified local native
caller to the current assignment and binding. An Admiral role flag cannot
authenticate a human approval. Unavailable identity fails closed.

A successful query or allowed decision exits 0. Invalid input values exit 2;
an unknown or ambiguous Task ID exits 3; a denied decision exits 4; unavailable
state exits 5. In JSON, a denied decision contains `decision.code` and
`decision.next_action`, while input, lookup and read errors use the `error`
object. Common refusal codes include CAPTAIN_EXECUTION_NOT_AUTHORIZED,
OPERATION_NOT_GRANTED, GRANT_INACTIVE, GUIDANCE_HOLD, TAKEOVER_RESTRICTED,
UNKNOWN_DELIVERY and LIVE_IDENTITY_UNVERIFIED. Click syntax errors occur before
the command can render JSON.

Use `task authority-challenge LOG TASK --input-file EVENT --expect-execution-version TOKEN`
to produce the exact bytes an enrolled Admiral signs with the
`lbkit-task-authority` SSH namespace. Use the existing operator-controlled Admiral
signer enrollment and principal. Apply the same event and token with
`task authority-record LOG TASK --input-file EVENT --signature-file SIGNATURE
--expect-execution-version TOKEN --json`. Keep input and detached signature inside
the coordination root. The signature covers Run, Logbook, Task, current criteria,
prior journal and the entire event. Reissue a challenge after conflicting
changes. Read the execution version from execution context. The existing signer enrollment must allow the Task authority namespace.

Each event has a unique `id`, `kind` and `basis`. Additional JSON fields depend
on the event kind.

| Kind | Fields and meaning |
| --- | --- |
| scope | `scope`, `repositories`, `subject_id`, `session_id`, `operations`, `excluded_subjects`. Use joint for indivisible cross-repository work, coordination for no-repository coordination, or review for a named independent Sailor and explicit implementer exclusions. |
| grant | `subject_id`, `session_id`, `repositories`, `operations`, `expires_at` (offset-bearing ISO 8601). Applies only to Captain on the specified Task and actions. |
| revoke | `grant_id` naming the previous grant. |
| result | `ref`, `actor`, `subject_id`, `operation`, `repositories`, `performed_at` (offset-bearing ISO 8601). Attests the action against an already recorded result-source. |

The Task role and reason survive a runtime interruption. A saved session proof
must be refreshed when a native session changes. Grants stop applying on
expiry, revocation or a change to Task criteria. Result assessments are immutable
and use authority recorded at the stated execution time, so later grants
supply no earlier authority. The recorded result assessment concerns Task
authority. Existing sources without sufficient evidence remain unknown.
Existing execution, delivery, readiness, hold and repository admission remain
in effect. Repository tool enforcement is outside this interface.

## Coordination and write versions

Start with the [coordination command index](lb-cli.md#coordination-command-index).
Captain chooses the authorized next action. Reports never advance work, retrieve
runtime messages or authorize a later write. Reread the affected context after
each effect, conflict or change of coordinator term.

| Operation | Source for the next write |
| --- | --- |
| Unified Markdown edit | Current body. Inspect `sync_required` and explicitly run `log sync-state LOG` |
| Legacy document edit | `version_token` from `log context LOG --no-link-content --json` via `--expect-version` |
| Task assignment, binding, send or result source | `execution.version_token` from the main Logbook context via `--expect-execution-version` |
| Execution fact | `version_token` from `log execution context LOG --json` via `--expect-version` |
| Monitoring | `version_token` from `agent monitoring context` for unified Runs or `agent observation context` for legacy state |
| Workflow pair | Pair `version_token` from `workflow show NAME --pair --json` and the individual write's reviewed preview token |
| Card use | `preview` from the same `stack use` request with `--dry-run` |

For either layout, inspect the Task before choosing an operation.

```sh
lb log capabilities docs/example.md --task-id A --json
lb task show docs/example.md A --diagnostics --json
lb task result-status docs/example.md A --ref report.md --json
```

For an active legacy Task, preview a candidate submission with the current
document token and a reviewed result file. A pending Task refuses submission.
The legacy option is accepted even when omitted from unified command help.

```sh
lb task record-result docs/example.md A --input-file result.json --basis "Reviewed return" --expect-version "$DOCUMENT_TOKEN" --dry-run --json
```

After an authorized save, refresh the token before a separate `task accept`
decision. On a unified Run use `task artifact`, explicit synchronization,
`task result-source`, independent `task complete` and a final sync. Reconcile
unknown delivery against the original operation regardless of layout.
