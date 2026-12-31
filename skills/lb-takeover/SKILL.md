---
name: lb-takeover
version: 0.6.1-dev
description: "Use when Admiral explicitly instructs Captain to take over execution: Captain retains control until human-authorized release and checks authority for each operation. Recover ownership safely; repeated entry is idempotent."
---

Read the [document state and CLI failure recovery contract](../../docs/installable/document-state.md).
If lb is unavailable or crashes, notify the user and reconcile the available evidence;
report pending writes and verification gaps instead of silently stopping or bypassing CAS.


# Captain takes over execution

Read the [coordination contract](../../docs/installable/coordination.md#scoped-takeover-and-execution-handoff),
[configuration](../../docs/installable/configuration.md), current Logbook, applicable
reported design readiness, deliverable pointers and host instructions. Captain
retains coordination while executing directly. Status queries, progress refresh and read-only preflight do
not authorize entry.

A takeover request restricts delegation immediately; safe execution ownership is
a separate fact established in step 2.

1. Identify the problem/task/package, why direct work is needed, permitted
   operations and the observable exit condition. Explicit takeover covers the
   whole currently authorized advancement, including later lb-push tasks; only the
   human can narrow it or set a release condition. Verify the explicit Admiral
   instruction before entering. Route a difficult problem or repeated failed
   repairs through the owning Sailor or authorized reassignment while takeover
   authority is absent. Check each proposed action against the Task authority record and its actual operation permissions. Unsettled design goes to its responsible party. Use lb-plan for the
   scheduling impact and leave dependent work waiting. Takeover supplies no
   design authority. Experiments still need the bounded POC gate.
2. Inspect `lb task ownership LOG TASK --json` and resume the existing checkpoint
   when applicable. Check each direct business operation with `task execution-check`. For a new explicit
   [trusted local takeover](../../docs/installable/lb-cli.md#trusted-local-takeover),
   record the approved `local_scope` and use `task local-edit` with the current
   ownership ID after checking the decision basis. Do not query caller identity
   or request a second signature for these local reads and edits. Reject a stale
   owner, expired scope or unclear release. Other protected Captain edits
   require active takeover and a matching current edit grant.
   Release closes that edit path. Expiry, revocation and individual Task
   completion do not prove handback. Preserve coordinator identity and term.
   With the lb CLI, read execution context and record the already-given takeover
   instruction as an [execution record](../../docs/installable/lb-cli.md#execution-state-in-project-json),
   binding the actual Captain subject on a fresh Run and adding a current
   ownership observation in the same batch when one exists. For an existing
   Run, preserve its bound identity and recover the current ownership evidence. No
   extra confirmation or session metadata is needed. If this Captain already owns
   the scope, resume idempotently from the existing checkpoint, candidate, worktree
   and counters, after checking for actual conflicting operations. If no Sailor owns
   it, there is nothing to transfer. Otherwise recover the Sailor's candidate,
   worktree, uncommitted/user changes, prior attempts, live side effects, review
   counts and open duties. Resolve the coordination root and isolated business
   worktree to absolute paths; run document/runtime operations from the former and
   business commands from the latter. Follow [execution rules](../lb-push/references/execution.md)
   and [lifecycle operations](../../docs/installable/lifecycle-operations.md): preserve
   dispatch/run/package identity and use full Herdr IDs or a verified unique name,
   never list indexes. Prefer same-machine transfer; do not migrate work or
   credentials implicitly. Request release through the adapter's pause/release
   operation, never its package send. If pause is refused or unconfirmed, stop and
   report the pending owner. A request or receipt does not prove release. Do not
   kill operations, reset changes, or lose unrelated work and unsent human input.
3. Takeover changes execution responsibility, not the main Agent's identity or
   model; missing model metadata alone blocks nothing. Apply explicit host
   model/data restrictions to each actual operation and report a concrete blocker
   precisely. Do not claim a model switch or route taken-over work, including
   investigation, setup and self-checks, through any other agent, session, pane or
   model-backed helper; context/quota recovery is no exception. Leave a required
   independent review pending and report the conflict.
4. Record a newly established ownership observation, citing its source and the
   takeover fact ID, before business work; reuse an existing matching record. A
   caller judgment or requested pause is not a runtime observation. Thinking keeps
   reasoning, candidate and results. Use the [token workflow](../../docs/installable/lb-cli.md#target-file-tokens-and-a-minimal-recording-workflow),
   sync the page marker, update task facts through protected notes, and read both
   back. Non-CLI hosts use equivalent protected records. If evidence or recording
   is unavailable, report the gap without claiming active ownership.
5. Personally reproduce, investigate, edit and self-test in the verified isolated
   worktree, within host tool/browser and data rules. Keep owning the hard problem
   until it is resolved, a concrete blocker remains, or Admiral redirects it; do
   not delegate it back merely because it is difficult. Report precise findings
   without inventing success.
6. At each task's exit, record actual changes, candidate identity, checks and
   limitations as Captain's direct result; a diagnosis may finish while the
   business operation remains failed. During explicit takeover, continue later
   tasks with verified operation authority. Completion, skill switches and interruption are not handback.
   Enter [lb-handback](../lb-handback/SKILL.md) only on an explicit Admiral release or
   a met, previously authorized condition. Preparing a handback permits no dispatch. Handback is complete only
   after receipt/readiness and ownership/status reconciliation; then drop `👨‍✈️`
   from the very next message.

## User-facing line guidance

The [shared presentation and release rules](../../docs/installable/coordination.md#scoped-takeover-and-execution-handoff)
apply to both progress messages and the final reply; changing a task marker alone
does not release advancement-wide takeover.

In user-facing takeover findings, blockers and exit reports, apply the [locator guidance](../../docs/installable/coordination.md#human-facing-logbook-locators): identify the scoped Logbook task with its current `L50` position and name, and cite an exact status/criterion line when that is the subject of a decision. Keep runtime/worktree and result entries alongside it. This does not add a mode-switch confirmation.

After interruption, reread the checkpoint and actual disk/runtime state before
resuming. An older automatic takeover checkpoint supplies evidence for audit,
operation reconciliation and authorized handback. Recover an explicit Admiral
instruction before resuming takeover business work. Reconcile pending commands and partial ownership changes; do not repeat
side effects or silently resume stale Sailor work. Report the scoped executor,
current result and next action briefly; switching modes does not reset counters,
supply human confirmation for task state changes, or expand commit/push/publication authorization.

## Check readiness before the first business action

Run `lb log readiness LOG --task-id ID --actor ACTOR --action takeover --json`
using the actual Captain's subject identifier and a `LOG` path relative to the
effective `--root` or an absolute path inside it. Recheck `observations.inputs`
from the Logbook project root, even when invoking from a wider root. Use
lb-preflight to recollect affected in-flight observations recorded under the
old invocation-root interpretation. Apply current direct-execution
authorization and shared and takeover-specific preflight. Record
delegation-only handoff gaps with `action: dispatch` after checking the CLI
versions and implementation digests of all launchers sharing the run. Keep the delegation version blocker,
test rerun details and the Captain's actual first action as distinct evidence. If blocked, report the missing evidence
and recovery entry. If reconciliation is required, resolve the existing
operation before taking another business action. Ready permits proceeding
through the existing ownership, authorization and live identity checks.

Before the first business action, reserve it with `lb log takeover-start LOG
--task-id ID --actor ACTOR --operation-id OP --expect-execution-version TOKEN
--transition reserve --json`. Start only on a newly saved `may_start: true`.
Use the returned execution token to record `--transition started --evidence
SOURCE` after the first action. On interruption, retain the same operation ID
and reconcile from actual evidence. Use `not_started` only when the evidence
establishes that no action occurred.
