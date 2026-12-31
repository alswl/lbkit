---
name: lb-push
version: 0.6.1-dev
description: "Advance or resume a confirmed Logbook through its authorized endpoint. Preserve explicit Captain takeover across subsequent tasks; otherwise coordinate Sailor execution and recovery. Stop at human gates or concrete blockers. push means project advancement, not Git push; use lb-status for queries."
---

## Query plan without execution

If the user asks how to check progress or delivery and requests no execution,
answer with the query plan and next step. Do not run commands or start the
advancement sequence. Give a copy-ready shell block for the requested checks.
Use the Logbook path and stable Task ID supplied by the user in every command
that takes them. Quote actual values for the shell, including any delivery
reference supplied for verification. Replace the metavariables in these command
shapes with those values in the answer.

```sh
lb task list LOG --with-execution --json
lb task executor LOG TASK_ID --json
```

Tell the user to match the Task ID and the candidate delivery reference against
the current Task record, using `result_history[].ref` and the Logbook delivery
entry. If the user supplied a reference, give the complete command in a
separate copy-ready block, to run after confirming the match:

```sh
lb task result-status LOG TASK_ID --ref REF --json
```

If the reference is missing or the records disagree, have the user resolve it
from the Task record or with the owning Sailor before running result-status.
Never guess a reference.

When the user asks whether takeover still restricts dispatch or who should act
next, include the complete ownership command with the actual Logbook and Task ID:

```sh
lb task ownership LOG TASK_ID --json
```

Make the next step conditional on those reads. If takeover still restricts
delegation and no applicable release is recorded, ask Admiral for a release or
an ownership decision before dispatching or reassigning. If delegation is open
and the delivery needs clarification, follow up with the recorded Sailor.
Do not claim any observed status or completed operation in a query plan.

## Guidance handoff hold

When an actual signed guidance handoff may restrict this Captain, verify the
bound Logbook and inspection authority, then use
`lb agent guidance-handoff inspect --log LOG --json`. Do not enumerate the
operator's registry for synthetic, routine read-only or unrelated recovery.
Follow the [legacy signed guidance handoff](../../docs/installable/lb-cli.md#legacy-signed-guidance-records). During
the hold, read and reconcile within the permitted recovery flow. Do not
progress any task for this Captain, including work authorized earlier.


## Resume interrupted work

Start with `lb log recovery LOG --json`. Use `--live` only for authorized
configured targets. Reuse the original listener and answer attempts. A saved
cursor is historical. Check the listener lock before any restart. For unknown
delivery verify the original operation and session, and reconcile an outstanding
answer with `lb agent answer reconcile` using fresh observation context. Do not
resend, answer twice or start a second listener. Preserve human and ownership
holds. Historical coordinator evidence gives a new session no sending authority.

Captain retrieves the original reply in the Agent Runtime. Check binding, route,
criteria and authorization before recording a result. Keep late replies with
their original binding. On exit without a receipt inspect existing artifacts.
Neither exit nor message arrival completes a Task or transfers ownership.

## New-run CLI sequence

Before Task runtime actions explicitly run `lb log sync-state LOG --json`; do not
silently turn a status read into sync. Read `log execution context`, assign the
current subject, reread execution context, bind-execution with exact native identity,
then task agent inspect. Read fresh execution context and send with its token,
operation ID and live expected session/observation. Unknown delivery requires
reconciliation, never a new operation ID retry. No Dispatch/Attempt is required.

For binding/monitoring server scope, inspect `herdr status --json` on the selected
machine: read top-level server.session, using lb scope `default` for a running
unnamed server. machine=`local` does not mean server=`local`; do not guess server
scope or substitute a pane/Agent ID. Use the same observed scope for execution
binding and monitoring.

A durable inbox and every native wake route require explicit opt-in. Begin a
monitoring explanation with the observed inbox and channel status. If explaining
the lifecycle of an already enabled inbox, give the first-enable command as
setup only, then show saved-context inspection, gap and attempt reconciliation
before resume, and stop with unresolved Events preserved. An Orca structured
chat ID identifies the original conversation. State that a terminal handle
identifies a shell or mail sender and cannot substitute for that chat whenever
recovering mail or comparing mail and direct chat. Use the
[Herdr waiting procedure](references/herdr.md#wait-and-continue) to distinguish
inbox readiness from native channel eligibility. On a refused, busy, unsafe
or ambiguous route, report the exact reason and keep the original coordinator,
native session, server and operation. Preserve Events and drafts. Give the
authorized manual recovery steps from the saved context through the guarded
Event action, or give a single bounded managed foreground command with a
current token and the original listener handle. Include the exact server scope
and stable operation identifier in the preservation instructions. Never repeat the send, switch
routes implicitly or schedule model polling. In a command-only plan, put
critical conditions into shell comments and omit prohibited invocations.

Use agent monitoring context/configure and managed wait for verified native
sessions. Empty targets return no_targets; this is not business completion. Retain
events, answers and old bindings while handling late results. Sync does not change
assignee, authorize takeover, start agents or accept results.

# Advance authorized work

## Purpose and inputs

Execute the saved route to its authorized endpoint, preserving human gates and
explicit steering. Push means advancing work, not Git push. Read host rules,
[configuration](../../docs/installable/configuration.md),
[coordination](../../docs/installable/coordination.md),
[document state](../../docs/installable/document-state.md), and the current
Logbook/context, reported design readiness, preparation and execution records.
Use the responsible party’s pointer, conclusions and applicable confirmation.
Keep dependent work waiting if readiness is missing or stale. Check a POC’s own
scope, dependencies, endpoint and execution authorization. Do not inspect design
bodies or start host design workflows.
Reuse applicable confirmation and authorization; do not ask again merely because
an executor returned or the user asked for status.

## Judge and execute

1. Reconcile current Task facts, dependencies, ownership and actual observations.
   Run `lb log schedule LOG --resources FILE --json` with the current
   [resource declaration](../../docs/installable/lb-cli.md#scheduling-a-batch).
   Use `--live` only for authorized targets. Treat proposed_batch as a proposal.
   Review individual exclusions and the selected batch. Missing evidence,
   revoked grants and unknown capacity require the indicated checks.
   Query `lb task executor LOG TASK --json` by stable Task ID. Keep responsibility,
   assignment and live binding separate. Unknown, paused and blocked tasks remain
   visible, with their actual exit conditions. A cancelled dependency is not done.
   For a design delivery Task, wait for the host workflow return and keep its
   dependents pending. Scheduling the design deliverable does not start it.
2. Compose lb-plan/lb-preflight when the next step lacks a saved route or relevant
   preparation. Resolve CLI path arguments from the effective `--root`. Check
   saved `observations.inputs` from the Logbook project root and use lb-preflight
   to recollect affected in-flight observations recorded under the old
   invocation-root interpretation. Inspect concrete changed prerequisites and
   avoid repeated unchanged plan/preflight cycles or unrelated environment sweeps. A real material choice,
   human gate or unavailable dependency is a specific stopping reason.
3. Execute within the established mode. Honor an explicit Captain takeover across
   its authorized scope and preserve pending handoff ownership. When advancing a
   takeover, check for an applicable release, executable work and an authorized
   available recipient. When all apply, enter [lb-handback](../lb-handback/SKILL.md).
   A direction to retain control keeps Captain responsible for coordination.
   Read progress and registered deliveries for assigned Sailors in the
   authorized route. Set `LOG` to the actual Logbook path and read its Task
   list. Set `TASK_ID` to the matching stable ID from that output. Use the
   Task's recorded `result_history[].ref` and current Logbook delivery entry
   to identify the exact delivery reference `REF`.

   ```sh
   lb task list "$LOG" --with-execution --json
   lb task executor "$LOG" "$TASK_ID" --json
   lb task result-status "$LOG" "$TASK_ID" --ref "$REF" --json
   ```

   If the reference is missing or ambiguous, inspect the current Task's
   delivery entries and confirm the intended reference with the owning Sailor
   if needed. Report the gap if it remains unresolved. Run or suggest the
   result-status command only with the actual reference, passed verbatim.

   Routine inspection and scheduling need no new signature, Run claim or
   takeover. Keep dispatch subject to the current owner, release, readiness and
   transport checks. If takeover blocks delegation, inspect `task ownership`
   and resolve the existing release or ask Admiral for a decision before any
   reassignment. Resolve other blockers through the current Sailor, authorized
   reassignment or a human decision. Before doing business work in place of
   Sailor, Captain checks the specific operation with
   `lb task execution-check LOG TASK --actor captain --operation ACTION --json`
   and checks actual host and repository permissions separately. Plain
   `--operation read` checks business execution authority. If the user asks
   for an explicit check of Captain's coordination authority, use
   `lb task execution-check LOG TASK --actor captain --operation read --management-read --json`.
   Use this flag only with Captain and read. The result covers coordination
   records. Progress and delivery queries need neither authority check.
   Retaining control,
   small edits, and missing Sailors supply no Task authority. Recover prior automatic takeover records for
   reconciliation or authorized handback; further takeover execution requires
   an explicit Admiral instruction. Ordinary delegation
   uses the current Herdr skill and [collaboration reference](references/herdr.md).
   Do not add an executor or independent reviewer merely to complete a small
   authorized task; required independent checks still remain independent.
4. Before a long Captain action or managed wait, refresh the resource
   declaration for the current route, including every in-flight user of
   shared services, and rerun the live schedule. Progress selected work
   in order. For a new seat, use normal guarded preparation and bind it first.
   Before **each** new send, refresh shared resource occupancy and rerun
   the live schedule. Stop if the Task dropped out, evidence expired or a
   conflict appeared. Recheck the coordinator, recipient, readiness and
   authorization at the guarded send. No preview reserves a seat. Reconcile
   unknown delivery without resending. Repeat until no authorized dispatch
   remains before waiting.
   When verification fails, preserve the reviewed candidate and the failure
   evidence. Send the candidate reference, observed failure and retest criteria
   to the original assigned Sailor. Preserve the original conversation when
   its native binding still verifies. Reconcile an unknown delivery before
   resending or redirecting it. Verify the replacement candidate against the
   same criteria and keep any required independent review independent.
   At a protected macOS seat use the admitted host entry point and keep
   ordinary shell edits out of the repair or verification workflow. A task
   lease or Run claim does not supply a Captain edit grant. When a Run already
   has a current coordinator, use its recorded term and native identity for
   ordinary advancement without requesting another signature.
   When a session is
   unavailable, recover or open an authorized compatible seat and verify the new
   binding. If that fails, record the observed reason, attempted recovery, eligible
   recipients, and unlock condition on the Task using existing progress commands.
   Reassign through `task assign` with a recorded basis only when authorized;
   rebind against the new assignment revision. Capacity or recovery failure alone
   leaves the Task blocked. Give Sailor a self-contained instruction: Task identity, work, inputs, constraints,
   desired outcome, verification and escalation conditions. Sailor does not read
   or write Logbook or call Task mutation commands. Captain alone records work,
   correlates replies and handles old instructions or in-flight replacements.
   For external document writes, include the authorized update or create intent
   and the pre-write, readback and recovery requirements from the
   [delivery contract](../../docs/installable/lifecycle-operations.md#external-document-writes).
   Ask Sailor to return submission, body and placement, and overall verification
   separately. An unresolved receipt ID conflict keeps overall verification open
   after a successful readback.
5. Require actual recipient acceptance/decline correlated to the sent instruction.
   Delivery, readiness, silence and idle do not establish acceptance. An accepted
   already-authorized instruction may execute immediately without another approval.
   A superseded reply cannot transfer responsibility for the replacement instruction.
   In an established development and QA work package, keep routine repair and
   retest between the assigned participants on the fixed candidate. QA returns
   the quality verdict. Escalate a material disagreement or authorization conflict
   to Captain with the candidate, both responsibilities and the decision needed.
6. While Sailors run, read monitoring context and configure verified targets only
   when absent or changed. In Claude Code prefer native Monitor with managed wait
   --stream; foreground managed wait is the fallback. Reuse its listener across
   host yields. On notification read fresh context, then event defer/resolve or
   answer submit as applicable. For a worker return, follow step 7 before
   accepting the result. Unknown/submitted delivery requires reconcile
   without resend. Separately authorized external UI handling uses prepare before
   the action and caller-evidence reconcile afterward. Follow the exact commands
   in [Herdr collaboration](references/herdr.md). Receipt, handling and business
   completion remain separate. Open the exact attention target and read its
   request. For input missing from authorized sources that the current user can
   supply, ask the user directly for the exact item, pointer or decision. Keep
   the affected work open and preserve other workers' pending work. Route the
   question elsewhere only when the saved authority requires a different respondent.
7. Handle each worker return in this order.
   1. Receive and correlate the return with its dispatch receipt. Keep the result
      pending review. Receipt of a return does not accept the result.
   2. Before any result acceptance, refresh resources and rerun the schedule
      in step 4. Include any seat freed by the return.
      Dependencies that require acceptance stay blocked during this scan.
   3. Check the returned work against the actual contract. Record acceptance only
      when the result and required checks satisfy that contract.
   4. After recording acceptance, refresh resources and rerun the schedule
      for newly unblocked Tasks. Use the
      dispatch-first rule in step 4 before a long action or managed wait.

   Compose lb-update for progress/result writes and lb-cli for command selection and recovery; use
   the new-run sequence above for document and execution writes. Preserve their
   separate document-save and sync outcomes in the user update and final reply,
   including a failure that recovered during this invocation. Simple completion needs no mandatory
   Run, Result or invented start event. Record optional useful evidence; retain
   required candidate/independent-review checks. If a writer is unavailable, report
   the exact pending change honestly and continue independent authorized work.
   Close completed Task-specific takeover/handoff notes so they describe the
   finished responsibility. Preserve broader takeover scope and any real pending
   owner or in-flight work; a checked Task must not hide those obligations.
8. Continue with the next authorized action until the endpoint, explicit pause,
   real blocker or human gate. For an intervening status question, first read the
   minimum saved status and give the user the concrete current state and pending
   work **before opening the raw return or its attachments**. An announcement of
   the checks you will run does not give status. Then open the original return, reconcile it, and take the
   next already-authorized action in the same turn. A pause ends advancement,
   with any in-flight responsibility reported separately. Reuse an already-cleared gate while its scope and evidence
   still apply. Resolve any new gate before its affected
   action. A standalone status request authorizes no execution. Explicit
   stop/read-only steering wins.

## Runtime and lifecycle judgment

Separate Task pause from worker shutdown. Stop new dispatch when directed, inspect
in-flight work, and handle it through Herdr within actual scope. Do not close a
session solely because its Task paused. Keep uncertain delivery protected: inspect
before retry; a new operation ID does not make an unknown send safe to repeat.
Retain the in-flight binding and explicitly record that Captain owns its unresolved
handling and late replies, including in the pause status and handoff report.

Prefer foreground waiting within the current turn unless the verified opt-in
path is ready. Preflight records actual inner/outer yield limits and model
continuations over a long no-event window, plus working/tool-wait UI and
steer/queue behavior. A native registration authorizes its chosen queue or
mail channel only. A detached PID or stored receipt does not prove post-turn
handling. Keep the same-turn route available and measure no-event behavior
for each host independently.
Installation, skill discovery, runtime integration and session readiness are
separate observations. Missing/stale setup does not authorize personal hook updates.

Preserve host-configured runtime/model/permission restrictions and approved
workspace/cwd. Open/close only owned resources, without stealing focus. Do not
turn a terminal suggestion into human authorization or close unrelated resources.
Follow existing host delivery and cleanup rules; worktree deletion, commit, push,
merge and publication require their actual authorization.

## Output and exit

Report actual work and checks, remaining Tasks and precise blockers/gates with
current Logbook locators and usable delivery links. Attribute executor results;
keep business evidence in host-owned records. Do not claim whole-feature acceptance
from fixture tests or live compatibility from controlled observations.

## Check readiness before the first business action

Run `lb log readiness LOG --task-id ID --actor ACTOR --action dispatch --json`
for delegation, or select `--action takeover` for Captain execution. Use the
actual executor's subject identifier. If blocked, report the missing evidence
and recovery entry. If reconciliation is required, resolve the existing
operation before taking another business action. Ready permits proceeding
through the existing ownership, authorization and live identity checks.
Before a first-start delegation handshake, verify the absolute executable
path the recipient will actually use and record it as `work_context.cli_launcher`
in the binding. Read `--build-identity` from both launchers. Unknown or
different versions or implementation digests block the handshake and business
send. Report the observed identities and recovery step. On a same-machine seat
change, reuse applicable handoff evidence and recheck current identity,
authorization and build. An observed first action on the same binding permits
follow-up under the existing identity, delegation and delivery guards.
Record delegation-only gaps as `action: dispatch` after checking the build
identities of the launchers sharing the run. After an explicit takeover
instruction, Captain checks `--action takeover` against their own identity and
prerequisites before the first business action.
Keep version checks, transport, receipt and the first business action as separate
evidence.
When the runtime shows the action or establishes that it did not occur,
record a `business-action` fact for the original operation with the observed
source. If the outcome remains unknown, keep the operation pending
reconciliation before sending to that task again or changing its binding.

## Prepare each dispatch

Run `lb task dispatch-check LOG TASK --json` before preparation and after every
authorized step. Use `--live` only with permission. Reuse a verified binding and
listener. Reconcile unknown delivery only against the original operation.
For protected local launch verify the approved wrapper and Seatbelt preflight,
then the neutral Codex turn and Herdr host identity before binding. Keep binding
and sending on the trusted coordinator path. Refresh the execution or monitoring
token independently before each write and stop on coordinator term changes.
Captain supplies a self-contained package with goal, bounded scope, working
directory, constraints, output and blocker return channel. Keep Sailor outside
the Logbook. Immediately refresh shared resources and rerun `log schedule` before
sending. Retrieve the original reply in the runtime, verify source and artifacts,
resume via `task result-status` once and keep unresolved blockers open.
