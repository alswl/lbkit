# Lifecycle, close-out and learning operations

The [domain command contract](domain-commands.md) defines the canonical object routes, task/dispatch lifecycles and workflow availability. All commands below use the public concept-oriented routes; new templates start in draft.


These operations extend the existing lb skills; the host root AGENTS.md and current authorization govern access and writes. No command proves human authorization or business success. The CLI performs deterministic work; Captain checks completion and owns Agent-side Logbook writes; Sailor reports assigned work without Logbook access. Commands never commit, push, publish, control browsers or switch branches.

## Current facts and one page status

[lb-retro](../../skills/lb-retro/SKILL.md) owns cross-logbook retrospective work. Lifecycle management stays in plan/scaffold, push, update and status.

- plan/scaffold record draft, then ready after route confirmation. Ready does not authorize execution.
- push records active on actual authorized start, and resumes only with the applicable explicit resume instruction.
- update applies explicit pause/termination, reconciles reopening, and records completion after applicable returns and human decisions. A terminated logbook keeps unfinished history without scheduling it.
- status only reads these facts: no sync, GC or Task transition. An ongoing caller continues already-authorized execution after answering; a standalone query grants no execution authority.

`lb log state-set LOG --lifecycle draft|ready|active|paused|completed|terminated --basis REFERENCE` previews with `--dry-run`, then writes lifecycle metadata and one short page status together. It never changes a task checkbox, heading text or goal. Completed requires a nonempty settled checklist; the caller still verifies results and human decisions. Completed with new unfinished tasks is reported inconsistent by state. Normal task writes stop under paused/completed/terminated until an applicable transition; no status query reopens a project.

For unified Runs omit the document token on both commands and run `lb log sync-state LOG` after the edit batch. Legacy writes use the current Logbook token through `--expect-version TOKEN`.

`lb log sync` synchronizes Stage markers and maintains the applicable compact status summary. Legacy lifecycle is unknown until explicitly reconciled; a missing checkbox does not prove an active project. Legacy human status and commentary remain untouched; state-set refuses to overwrite them, requiring an explicitly authorized local migration first. Repeated sync must preserve one line, never append a second. New lifecycle pages show only lifecycle, short Stage identifier and at most one qualifier; detailed tasks and runtime IDs stay out of that line. During unresolved 🔮 only state-set pause/termination may update its metadata and generated line while preserving the gate. Other existing write refusals remain in force.

At each accepted return, keep a concise current task result, usable artifact entries and remaining responsibility. Use `task note --kind 状态 --replace-line` for an existing Agent current status. Historical conflicting statuses require a protected local consolidation, preserving human comments and significant decision/recovery references in Thinking. Do not append polling, every retry, timestamps or model counters to main tasks. Thinking keeps significant events, not a full terminal transcript.

## Who checks delivery links

`lb-update` owns delivery/close-out reconciliation. `lb log links audit LOG` inventories artifact-annotation links as required delivery entries; background links remain references. Actual business checks belong to the owning Sailor, dispatched via lb-push only within execution authorization. Update-only reports a missing check without dispatch.

Sailor uses the appropriate approved filesystem/browser/service CLI and returns the observed candidate, entry, time, access conditions and result. Captain checks correspondence and readiness. Register local, remote or HTTP(S) observations with `lb log links record-check`, current token, dry-run and write. Put non-secret machine/access conditions in `--basis` and identify the candidate in `--result-identity`. `verified`, `unavailable`, `revoked` remain the outcome values. This stores evidence; it does not fetch or authenticate. Never include credentials or signed URL secrets.

Audit probes existence only within the host root. Existing local bytes do not prove content or candidate correctness; outside-root and remote links need supplied observations. Changed target/context/acceptance/artifact invalidates the matching observation. Check replacement locations before cleanup and final delivery locations after cleanup. Keep the original delivery/cleanup responsibility open when its required entry is unusable; preserve recovery material. Historical reference failure alone is not a new gate.

### External document writes

The responsible Sailor applies these rules through the host's approved document
tool. An explicitly authorized direct executor applies the same rules. Preserve
the authorized operation: an update targets the existing document, and a create
targets a new child of the specified parent. A title, path or URL is a locator;
resolve it to a stable service identity before relying on it.

1. **Before writing**, verify the executor's permission for the specific operation
   and resolve the original target ID for an update. For a child create or an
   update with an expected parent, verify the expected parent's stable ID and
   node type. Verify the existing relationship on update and that the node can
   accept children on create. The requested template may itself be that parent;
   an authorized template body overwrite updates the template's original ID.
   For a root-level or standalone update, verify the authorized root location
   or explicit parentless status. An unknown parent relationship does not
   establish either. Read the latest relevant baseline and preserve concurrent
   edits. Use a service-side revision precondition or equivalent protection
   where available. Re-read and reconcile conflicts before retrying; stop if
   the tool cannot protect the approved change. For child creation, retain any
   service-supported operation or idempotency identity for recovery.
2. **After writing**, read back the original authorized target ID for an update
   or the resulting child ID for a create. Verify the identity and intended body,
   including concurrent edits to preserve. Retain the original receipt alongside
   readback evidence. For a child create or update with an expected parent, verify
   the document's parent ID and query the expected parent's directory membership
   for that same child ID. Both
   observations must match the authorized parent and verified document ID. For
   a root-level or standalone update, verify the authorized root location or
   explicit parentless status on readback. Missing, conflicting or unknown
   required observations keep delivery open. A receipt or title/path match
   alone leaves the result unverified.
3. **On retry or recovery**, reconcile against the original operation and
   reuse its child identity whenever the service can establish it. Look up the
   original operation when supported. Replay with the same operation identity
   only if the service guarantees the same result identity. Repeat the applicable
   readback checks before reporting verification. If an unknown result cannot
   be reconciled and idempotency cannot be guaranteed, leave it unverified and
   avoid another create. If capabilities or permissions are insufficient, report
   the specific gap and preserve the requested update/create semantics. A copy,
   replacement document or alternate parent requires separate authorization.
4. **Before reporting or recording overall verification**, check all evidence
   for unresolved conflicts, including the write receipt and every applicable
   readback. A receipt naming a different ID from the authorized update target
   is a blocking conflict, even when the original target's body and placement
   read back correctly. Keep overall verification `open` until the service
   reconciles the receipt attribution for that same operation. A later successful
   readback cannot reconcile receipt attribution. Preserve both observations and
   seek service-side evidence through the responsible executor without repeating
   the write, replacing the document or writing to the other ID.

Report the observed submission or write outcome, the body and placement checks,
and overall delivery verification separately. Record a successful body or
placement check as an observation even when overall verification is `open`. If a
requested result uses `placement` and `verification_status`, populate each from
its own evidence. Return the operation, stable target/result ID, relevant baseline
or concurrency guard and any unresolved gap as attributed evidence. Include
the applicable parent ID, node type and directory evidence, or the verified root
location or parentless status for a root-level or standalone update. Include the
usable entry and result revision when available. Captain aligns the return with
the Task. `lb` inventories links and records observations; it has no service
document write or verification capability. Independent acceptance still follows
the Task's own criteria.

## Run events and close-out

Captain records coordination events during lb-push; Sailor returns actual first acceptance/correction and execution facts. `lb-update` records reconciled outcomes and performs Stage/logbook close-out. Use the adapter to resolve the unique Thinking, then supply its path explicitly. For a unified Run, the CLI verifies that the supplied document is a companion of the selected Logbook. The host adapter still identifies the role of each companion.

- `lb log context THINKING --json` gives the token for the Thinking bytes and its bound event stream. Read a fresh token after an append or a document edit.
- `lb log events record LOG --thinking PATH --input-file FILE --expect-version TOKEN --dry-run --json` appends a validated event. Repeat without dry-run only after reviewing the diff. Unclosed fences/comments refuse append without mutation; the preview diff shows the proposed event and changes no files. Inputs stay inside the approved root; scratch files are not deliverables.
- `lb log report --view metrics LOG --thinking PATH --run-id ID --scope logbook|EXACT_STAGE --json` computes the shared event model. The old run-metrics.py entry delegates to this same calculation.
- `lb log report --view closeout LOG --thinking PATH --run-id ID --scope logbook|EXACT_STAGE` prints a human-readable report. Add `--json` for state, checklist counts and open responsibilities, delivery inventory, metrics, runtime cleanup, decision, and the check results below. Missing Thinking/events gives explicit unknown metrics coverage.

Closeout JSON adds `structure` with `status` (`passed` or `failed`) and
`diagnostics` (the [check diagnostic shape](lb-cli.md#checks-status-and-limits)).
It reports structure for the whole Logbook, including when a Stage is selected.
`link_conclusions` contains the `verified_valid`, `verified_invalid`, and
`unverified` arrays. Entries use the same shape and scope as `delivery.links`
(`line`, `label`, `target`, `task`, `required`, `outcome`, `existence`,
`basis`). A Stage scope includes links owned by Tasks of the exact Stage.
The `required` flag identifies Artifact links. Other links are references and
their conclusions do not gate `delivery.delivery_ready`. Closeout reports
findings on exit 0. Argument, path and companion read errors keep their existing
exit behavior. The metrics view keeps its existing output in both modes.

Closeout text includes elapsed, wait, interruption, combined unavailable and
remaining wall time, human interaction totals and categories, and first-pass
counts and rate from the metrics report when available. It shows the available
counts or intervals and explains missing values when event coverage, boundaries,
or first outcomes are incomplete.

To reproduce the check and closeout output, use a disposable fictional
`delivery.md` with a valid delivery Stage, an Artifact link to an existing
file inside the fixture root, and a reference to
`https://example.org/reference`. Run these commands, add an Artifact link to an
absent in-root file and repeat, then append an empty delivery Stage and repeat.
Check exits 0, 1, and 1 in both modes. Closeout exits 0 in both modes for each
fixture. The empty Stage changes the structure result to `failed`. The
existing path is reported as unverified until an applicable observation is
supplied. A legacy `unavailable` observation for the external reference,
such as an access refusal, still leaves the reference unverified in both reports.

Run from the lbkit checkout. Set `LOCKED_PYTHON` to the absolute path of the
Python executable in the existing locked environment. Set `FIXTURE_ROOT`
to the absolute path of the directory containing `delivery.md` and its
local artifact. The assignments below use a checkout-local environment and
an example fixture directory. Replace either path to match your setup.

```sh
LOCKED_PYTHON="$PWD/.venv/bin/python"
FIXTURE_ROOT=/tmp/lbkit-closeout-example

"$LOCKED_PYTHON" bin/lb --root "$FIXTURE_ROOT" log check delivery.md
"$LOCKED_PYTHON" bin/lb --root "$FIXTURE_ROOT" log check delivery.md --json
"$LOCKED_PYTHON" bin/lb --root "$FIXTURE_ROOT" log report delivery.md --view closeout
"$LOCKED_PYTHON" bin/lb --root "$FIXTURE_ROOT" log report delivery.md --view closeout --json
```

A unified Run retains new events as independent facts scoped to the companion path. Explicit `lb log sync-state THINKING --json` refreshes the Thinking projection and preserves those facts. Metrics include retained legacy events. Legacy runs keep the existing sidecar writer. Replay an identical event with the current token to get a no-op. A changed payload for the same run/event identity, an incorrect companion or a stale token is refused. For unified runs an invalid event payload or event identity conflict exits 2. A stale token or incorrect companion exits 4. Keep event JSON out of Thinking prose. Wait/interruption intervals use unions, not duration sums. A recovery or skill switch does not reset run/package identity. Later defects correct an erroneous first-pass pass. Unknown interactions, partial timing and absent denominators remain unknown. Remaining wall time is not net execution time. The report does not run cleanup, complete human tasks, accept deliverables or create new obligations.

Before reporting missing returns, inspect the supplied input files in the authorized
task directory, including JSON. Reconcile them with saved `skill usage`: an empty
store is not evidence that the supplied returns are absent. Record each applicable
usage object using the [usage contract](domain-commands.md), then read back the
saved records. Unknown timing or remote accessibility does not block independent
usage recording. If a run ID is unavailable, report that metrics gap without
inventing an ID or withholding the other authorized updates.

For every required missing observation, report the existing responsible role or
repository, the evidence needed and the action that resolves the gap. When no
owner is recorded, mark ownership unknown and assign Captain the coordination
action of resolving it; do not invent an assignee or dispatch new work.

At Stage/project close, update reports elapsed/wait/interruption coverage, human interaction count and first-pass numerator/denominator with scope. Unknown metrics are not an extra Stage gate. Keep the compact summary in Thinking, not a growing block at the top of the Logbook.

## Workflow CLI

`lb-workflow` owns semantics and authorized template maintenance; `lb-scaffold` owns creation and adapter bindings. The docs-only routes below remain available for legacy consumers. New managed startup follows the [pair CLI contract](lb-cli.md#workflow-pairs-and-create-once-startup). Skills own semantic decisions and orchestration; each CLI mutation owns one file only. Run check before rendering. Check reports a structural-marker subset and its coverage; it does not certify semantics or real use. For an authorized template revision, prepare a complete candidate inside the approved root, then use `workflow update NAME --content-file FILE --expect-version TOKEN --dry-run`; inspect the diff, write and reread. Replace uses CAS and touches neither companions nor instances. For a new template, the skill prepares its approved docs directory and reviewed candidate; `workflow create NAME --content-file FILE --dry-run` previews one canonical file, then creates it without overwrite. It does not create directories or companions. For workflow render or log create supply `--expect-version` from workflow show plus `--input-file FILE` containing exactly:

```json
{"date":"2026-01-01","working_directories":"- local\n  - `/approved/example`","rulings":{"SUBJECT":"Example"}}
```

Rulings map exact placeholder names (without brackets) to values. Date and directories are the other two slots. Render preserves declared fenced YAML front matter; supply its placeholders, including prev-run where present, through rulings. It replaces only a standalone `<WORKDIRS>` or a contiguous directory list, preserving following prose/rulings. Ambiguous directory layouts are refused for explicit template maintenance. Substitution is one pass. Render refuses remaining placeholders or legacy ambiguous template layout.

Follow the [numbered scaffold guide](../../skills/lb-scaffold/SKILL.md#initialize-a-run-instance) for creation and continuation. Preview `lb log create LOG --from-workflow NAME --input-file FILE --expect-version TOKEN --dry-run --json`, then preserve the successful apply JSON. Create validates and publishes only the main Markdown under an existing approved parent, with exclusive creation. The receipt records the output path and provenance. After verifying Prompt and Thinking through the host adapter, persist and verify the provenance in Thinking before `log init-state` with both `--document` arguments. Use the same main path on resume. Before resuming writes, compare any existing Run identity with the full set of paths from the host adapter. Retain a matching Run. A different binding set requires host resolution because initialization fixes those paths.

An interrupted `log init-state` reserves its target name, main and companion paths in the project. Recover through the exact verified CLI invocation under its original authorization, including when the final state file is visible. The CLI verifies the reservation and retires its temporary files. A completed repeat returns `changed: false`. Preserve the files and stop for human resolution if ownership, bindings or authorization are uncertain. Manual publication, archival or cleanup of Run state and reservation files is outside the scaffold contract.

### Resume a workflow pair

Use [instance status](lb-cli.md#resume-an-instance) before creation and after
every approved step. Verify the selected pair, target path and three input
slots. Preview and apply the main creation once. Preserve its original private
receipt. A current render or existing Run ID cannot establish original creation.

Pass the original receipt to the status query and resolve any mismatch before
continuing. Preserve existing Prompt and Thinking files, including human edits.
Verify both role paths and the output owner through the host adapter. When an
external action has an unknown result, reconcile its original receipt first.
Only initialize after checking the entire binding set. Reuse a matching Run,
identify missing Tasks and explicitly sync changed documents. Read back
the result before handing off. The query never creates a companion or Run.

### Workflow creation receipt

Save the receipt's `provenance` object verbatim in value under a single top-level `## Workflow creation receipt` section in the host-resolved Thinking Markdown. The section contains just one fenced `json` object with `workflow` (the resolved template at `workflows/NAME/docs/FILE.md`), `template_digest` (the original template version token), and `inputs` (the three original slots). Preserve the whole successful apply receipt or equivalent evidence in approved recovery storage, including its association with the original Logbook path. The [document adapter workflow](../../skills/lb-update/references/document-adapters.md#settingsdocumentsadaptermind-forge) governs the authorized body edit and readback. A resumed write may reuse an identical section. Leave interrupted or uncertain writes pending until readback resolves them.

After initialization, identify Tasks and sync the Logbook projection. Check the Logbook with `lb log check LOG --no-link-content --json`, then run `lb workflow diff THINKING --json`. The Run identity verifies bindings. Companion content and roles come from the host adapter. Diff reads Thinking Markdown directly even when its projection is missing or stale. Only refresh an existing stale companion projection when a separate authorized CLI operation needs it and the document already supports that projection. Resume by checking the actual Markdown and bindings. Keep ordinary companion Markdown in its host format.

For a managed receipt, diff verifies that the recorded path still identifies the workflow's template. For legacy records, pass the document with the existing workflow record. The result returns `pinned`, `current_digest`, `changed`, and `instance_modified: false`. The comparison is read-only. It reports current template drift and relies on the host's evidence for the origin of the saved receipt. A missing or duplicate record refuses readback. A template link or workflow name on a historical document is a reference. Keep those references without registering creation provenance unless original creation is independently established for that run.

Catalog and structural checks are derived views. Contract-valid does not mean real-instance-validated. Installer name conflicts preserve host copies instead of replacing them.

## Main-branch retrospective

During execution, Sailor supplies actual skill usage and lessons; project Captain saves significant facts immediately. At close-out update leaves concise feedback and source references. Invoke lb-retro on the host main branch for cross-logbook synthesis; it is not a compulsory task in each project and installs no scheduler.

`lb feedback scan --since YYYY-MM-DD --ref master --ledger PATH --json` reads a fixed committed snapshot and reports uncommitted exclusions. An existing ledger is optional for scanning. It returns candidate source occurrences, not AI-assigned defects. Other branches/worktrees and their unmerged returns are not inspected; an empty scan is not proof that no such feedback exists. Historical backfill stays distinguishable from this period's actual incidents. Explicitly classify original sources before proposing a fix.

`lb feedback show --ledger PATH [--id ID]` reads existing findings and its token. `feedback record/update --ledger PATH --input-file FILE --expect-version TOKEN --dry-run` writes accepted maintenance on the master checkout, preserving old prose. It refuses writes on another branch instead of switching. Records carry stable IDs and three separate dimensions: disposition, implementation/verification, actual adoption references. A verified implementation needs evidence; planned usage does not count as adoption. Closed findings remain. Source IDs are durably recorded before suppression on the next scan; there is no time-only checkpoint that can skip unsaved findings. User approval/scope gates still govern implementing proposed changes or adding tasks.

## Same-machine runtime identity

New packages prefer the Captain's machine unless an already authorized remote requirement justifies another. This changes neither model/deployment constraints nor directories. Existing remote work is not migrated or stopped automatically. Raise core direction/permission/capability questions early with facts, impact and a recommendation; continue routine technical judgment within authorization.

Use `agent bind` for dispatch-bound full handles and `agent inspect --live` for
runtime observations under the [domain contract](domain-commands.md). Saved bindings
are not live proof. `agent send/close` require a matching live session and observation;
missing runtime session identity refuses control. There is no separate runtime record
model, caller-supplied observation checker or alias command family.

## Atomic operations and skill orchestration

Do not replace lb-workflow or lb-scaffold with a workflow executor CLI. The skill authorizes and reviews semantic changes, chooses inputs/output, orders commands, verifies companions and handles partial completion. Each write command reports only its file effect. Closeout aggregates recorded evidence, not live session cleanup; lb-update aligns returns and the authorized execution flow checks/releases actual Herdr resources. No new session inventory or cross-branch scheduler is introduced.

Machine records and recovery follow [document state](document-state.md). Skills
notify users when lb fails and continue safe authorized work under its fallback;
missing tooling never turns an unrecorded outcome into accepted state.
