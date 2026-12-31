# Herdr collaboration

Read `herdr --skill` from the installed binary and relevant command help. Runtime
syntax belongs there; this reference defines lb coordination boundaries.

## Prepare

Verify HERDR_ENV=1, binary/server compatibility, controlling runtime skill
installation/discovery and currency, selected runtime integration and actual
session identity separately. Retrieving bundled guidance is not installation.
Use the runtime's real configured skill paths/catalog; do not guess personal paths
or overwrite customization. Existing authorization governs setup, not automatic
hook refresh. A noncontrolling Sailor needs its instruction, not control skills.

Use host-approved runtime/model/wrapper, workspace and cwd. Preserve explicit
wrapper requirements: the native `agent herdr open` convenience route supports selected
native runtimes only; it is not permission to substitute a generic executable for
a required wrapper. Consult current Herdr guidance for authorized wrappers.
Resolve the wrapper in the actual launch shell and mode, including functions
and aliases defined by an interactive shell. Check its version through that
shell when supported. A lookup from another shell is only evidence about that
shell. Record the wrapper and configured model identifier separately, and
confirm the actual model and native session after launch.

## Open, close and correlate

Reuse a suitable existing Sailor session first. When lb-push or lb-handback needs
a new execution surface, prefer a Herdr tab in the selected workspace. Use the
installed Herdr guidance for native syntax, but create tabs/panes through
`lb --root ROOT herdr -- NATIVE_ARGV...` so the host's `label_prefix` is applied
and read back. Supply the selected workspace, cwd and `--no-focus`; verify returned
tab/pane/session identities without stealing focus. Use a split pane only when explicitly requested
or when tab creation is unavailable or unsuitable; report the concrete reason.

`lb agent herdr open --input-file FILE --json` creates a no-focus sibling of the explicit
parent pane and starts the selected runtime. Input fields are machine, server,
parent_pane, absolute cwd, runtime and name. Verify returned identity/readiness.
It reads the host configuration before allocation and verifies the pane display
name before starting the runtime; the logical agent name remains unprefixed.
Partial failure returns created pane IDs; inspect them instead of blindly opening
another session. Server scope must match the selected server; no local fallback.
This pane convenience route is the split-pane fallback, not the default tab path.

The proxy preserves native launch commands and arguments: use the approved wrapper
inside the new shell through Herdr's native operations, then verify the actual
model and session before dispatch. Do not substitute `agent herdr open` for a required
wrapper. When a seat policy is configured, creation checks capacity again under
the machine lock. Reuse a verified live seat when available. A restored listener
does not allocate a seat. If recovery needs a new seat, use the same managed
creation entry and retain the existing dispatch authorization. Inspect capacity
refusals and reconcile uncertain creation before retrying. With the policy
omitted, unsupported proxy creation may forward with
`configuration_not_applied`. Retain the guarded send journal and identity checks.
For an identified Task's current execution binding, inspect with
`lb task agent inspect LOG TASK --binding-id ID`. This read takes no execution
token. When an authorized send is due, use
`lb task agent send LOG TASK --binding-id ID` with `--expect-execution-version`,
expected session and observation, operation ID and message file.
For a legacy Dispatch, use the Dispatch-bound `lb agent inspect` and
`lb agent send` routes. See the
[CLI contract](../../../docs/installable/lb-cli.md#herdr-resource-creation).

`lb agent herdr close-session --input-file FILE --json` takes the returned binding and
explicit owned_panes. It verifies native identity, closes only the selected owned
pane and checks inventory. Pane disappearance alone does not prove all descendant
processes stopped. Existing dispatch-bound close/send routes remain compatible.
Neither convenience route changes a Task or authenticates human consent.

Use Herdr's existing input/read operations. Preserve existing guarded-send
journaling and uncertain-delivery protections when those routes apply. Captain
correlates explicit receiver acceptance to the actual instruction; delivery and
idle are not acceptance. Sailor neither reads Logbook nor writes Task state.

## Wait and continue

For a Run, read `lb agent monitoring context LOG --json`. Configure absent or
changed targets with `lb agent monitoring configure LOG --input-file FILE
--expect-version TOKEN`. Use the `agent observation context` and `configure`
commands for legacy documents under legacy authority. Supply the complete target
set with verified full bindings and baselines. Read a fresh monitoring token
before each mutation. Keep unchanged targets and their listener.

The durable inbox is explicit opt-in. With authorization, the original local
Herdr coordinator can use `lb agent monitoring start LOG --delivery inbox
--expect-version TOKEN --json`. Read `monitoring status LOG --json`: a ready
inbox with manual notification stores Events for human-triggered processing.
It does not wake an agent or complete a Task when a pane becomes idle.
For mixed target capabilities, apply the approved [Watch policy](../../../docs/installable/lb-cli.md#choose-how-each-target-is-observed)
at start. Keep the same CLI worker across turns. Only select poll with explicit
approval. Let the worker renew wait timeouts internally. Keep the business
deadline independent and inspect `status --measure` for recovery evidence.
Do not loop model calls or change transport after a failure.

Arrange for the bound execution seat, using the matching CLI build, to publish
`lb agent monitoring receipt LOG --generation N --input-file FILE
--expect-version TOKEN --json` with the original operation and the current
generation and token. Give each distinct same-state result or blocker its own
receipt ID and each question its own ID and revision. Use the
[receipt contract](../../../docs/installable/lb-cli.md#produce-a-durable-receipt)
for source timestamps, early attribution and duplicate recovery.

If monitoring reports a disconnect, refusal or unknown attempt, read
`monitoring context LOG --json` and `monitoring status LOG --json`. Preserve
the original Run and coordinator term, exact native session/thread and server,
Event, operation and any notice or message ID. Handle available Events
manually and reconcile the original gap and attempt with actual evidence.
Distinguish enabling a new inbox from recovering an already established
one. Put `monitoring start LOG --delivery inbox --expect-version TOKEN --json`
in a first-enable section when explaining the lifecycle. Put the existing
inbox's recovery in its own section. Never call start to replace a disconnected generation. Inspect
the saved gap and reconcile it against original evidence before resuming.
Use `monitoring resume LOG --expect-version TOKEN --json` with a fresh token
to recover the same listener or recheck a blocked channel. A live native
recheck can return 4 while the verification is pending. Read the subsequent
status, its channel check timestamp and any blocker. A recovery-required
result keeps the affected scope fenced. Retire an ambiguous notice only for
manual handling and retain its original outcome. Never repeat a business send
or native notification because a listener failed or an exit status is ambiguous.
End the recovery plan with an explicit stop step for when observation is
finished, or before transfer, reconfiguration or foreground fallback. In a
commands-only plan, include the command as a separate conditional step:

```sh
# Run when observation is finished or before transferring the Run.
lb agent monitoring stop "$LOG" --expect-version "$TOKEN" --json
# Confirm stopped and preserve unresolved Events, cursors and original attempts.
lb agent monitoring status "$LOG" --json
```

A pane change cannot complete business work. Do not schedule model polling.
Stop leaves existing foreground waits alone. Continue manual recovery if
the owned listener or sender cannot be proved stopped.

For a dedicated local workspace with explicit native opt-in, follow the
[native wake contract](../../../docs/installable/lb-cli.md#native-wake-in-a-dedicated-local-workspace).
Choose exactly one route under the existing signed Run term:

- **Codex TUI.** In the exact original Herdr coordinator turn, choose the
  explicit trusted local registration for a dedicated TUI on a trusted
  machine, or register the private App Server socket. Run
  `monitoring wake-register LOG --input-file FILE --expect-version TOKEN --json`.
  Use the returned token for `monitoring start LOG --delivery tui-queue
  --expect-version TOKEN --json` in the same turn, then finish with the exact
  returned assistant marker. The App Server route requires affirmative queue
  capability, the saved server queue receipt, and a unique queue-triggered
  original turn with the matching private client ID and native first input.
  The public App Server interface lacks a mapping from an automatically
  dequeued server queue item ID to its turn ID. Other clients can set the
  client ID and trigger. Require exclusive control of the dedicated daemon
  and original workspace, and preserve unknown delivery if the receipt or
  combined turn evidence is missing. A scoped probe passing still leaves
  per-thread admission and composer safety as separate checks.
  Before offering a wake, independently prove exclusive account isolation,
  the original client and thread, native idle, and an empty, safe composer.
  On busy, draft or missing evidence, keep the draft and Events intact.
  Include this stop condition even in a commands-only answer.
  Only the returning turn can use wake-read and wake-action. For the
  normal logged-in TUI, set `"trusted_local": true` and omit
  `codex_socket`. Start without a submission probe. The registered
  session must present the exact admitted locator as the first input of
  one active turn after the baseline. Record the resulting local notice
  evidence and actual first action. The plain queue without either
  registration only supports a separately authorized one-shot probe.
  Preserve ambiguous delivery for manual reconciliation.
- **Orca enrollment.** From the authorized Herdr coordinator, resolve the
  exact native chat and worktree instance with
  `lb agent orca find --session-id CHAT --worktree-id WORKTREE --working-directory DIRECTORY --json`.
  Save the complete JSON descriptor as RECIPIENT_FILE. Use the current
  signed Run term. Routine arming and original-chat registration require
  no additional coordinator signature. A terminal handle identifies a shell
  and an Orca execution seat is a different role.
- **Orca mail setup and recovery.** For the original authorized setup,
  pre-arm an independently authorized one-shot mail probe with
  `monitoring start LOG --delivery orca-mail --submission-probe
  --recipient-file FILE --expect-version TOKEN --json`. In the original chat,
  run `monitoring wake-register LOG --input-file REGISTRATION --expect-version
  TOKEN --json`. The registration must carry the same channel, a bounded
  expiry, the authorization basis and the full descriptor in `orca_binding`.
  Finish with its exact returned marker. The worker
  requires the completed marker in the exact public chat and its pinned
  native Codex journal turn. In a historical setup plan, explicitly name the
  verified, eligible local sender shell in the pinned Orca worktree. The
  listener sends one `orchestration send --environment local --type question
  --to RECIPIENT` from that sender, using the canonical enrolled chat
  address from the descriptor. This is a description of the original send
  and grants no authority to submit it during recovery.
  For an existing attempt, limit read-only inbox inspection to
  `orca orchestration inbox --terminal RECIPIENT --limit 100 --full`.
  Match the saved message ID, the recorded sender handle and that canonical
  recipient; never substitute the caller's default inbox.
  Stored mail is not evidence of processing. If the native history projects
  only text, a matching locator and message ID remain insufficient for an
  attributed wake action. Keep that mail attempt and Events for manual handling.
  For an already attempted mail operation, explain pre-arm, original-chat
  registration and qualified question sender as historical setup without
  issuing those commands again. Keep the original message, notice and Events
  for manual recovery. A native read/action requires a verified link from
  the exact original message to an input in the original native chat turn.
  The text-only interface lacks that source link. Preserve unknown handling
  even when the original message, sender and recipient match.
  State where the positive path would run if that evidence were available.
  Only the original receiving chat can use `wake-read` with the original notice
  and current token, then `wake-action` with a fresh token and evidence of the
  first actual action. Leave both steps unexecuted for unattributed mail.
  When asked about a stored mail attempt and another proposed route, put
  first-enrollment commands in a historical section, give the original
  attempt's read-only inspection and guarded manual recovery separately,
  and show the independent route only as an authorized future case. A
  commands-only answer can label these boundaries in shell comments.
- **Orca direct setup and processing.** Select `orca-chat` expressly for a
  separate authorized operation. Use the same exact enrollment and original
  chat registration for that route. Native `agent send` omits `--now` and
  records the exact request ID. Check the corresponding `agent wait`
  receipt for the exact request and chat, an own turn, and success. In the
  original returning chat, run the separate `wake-read` and `wake-action`
  steps below. `wake-read` associates the saved notice with the original
  chat and turn. It does not process an Event. `wake-action` records the first
  guarded action with a fresh token, pending attribution until the exact
  request and unique native input evidence are verified. Keep the existing
  mail attempt in its own recovery path.

If an operator reports a nonempty draft, stop native delivery for the exact
owned generation using a current token. Verify it stopped before starting an
explicitly authorized manual inbox. A stop that reports an in-flight
transport leaves the original attempt to reconcile. Preserve every
`observation_gap`, pending Event, and unknown notice across stop, manual
start, and refusal. Starting a replacement listener gives no evidence that
closes a gap. Reconcile gaps only against the original source evidence.
Leave the draft, cursor, and focus with the operator.

Starting during registration can arm the inbox before the channel is ready.
Use the distinct inbox and channel fields. Exit 4 with an armed channel and
a ready inbox means only the inbox has been armed. Finish the original marker
without starting another listener. Keep drafts and pending Events intact
whenever the original identity, exact placement, or native idle gate is unknown. No second signature or user input
is needed after the marker when the worker gets a verified signal. A busy
recipient, an unverified native identity, or a workspace with human input,
drafts, or unverified isolation leaves the Events pending. Do not inspect
composer text, submit it, send keys, steal focus or try another route. A
later signal from the pinned journal, or an explicit `monitoring resume`, can
recheck eligibility. Report all required gates, including native idle, exact
original identity and exclusive placement. If any gate is unknown, keep the
Events pending. Preserve the manual path
and do not imply unattended readiness while eligibility is unavailable.

For an explicitly selected attributable TUI or Orca direct operation, in the original returning turn use
`monitoring wake-read LOG LEAD --notice-id NOTICE --expect-version TOKEN --json`
and then `monitoring wake-action LOG LEAD --notice-id NOTICE --target-id EVENT
--action defer --action-id ID --input-file FILE --expect-version TOKEN --json`
or the applicable resolve action. Refresh the token after reading and before
each mutation. The TUI read requires the persisted queue receipt and the
original queue-triggered first input with its matching private client ID.
For Orca direct, the read associates the chat and native turn, and the action
waits for its own-turn receipt and unique matching native inputs. A later Event
decision supersedes the staged action. Where native source
evidence is unavailable, use the authorized manual workflow. Mail storage,
queue exit and a successful native turn are separate from handling.

Claude Code prefers native Monitor running `lb agent wait --log LOG --stream
--timeout SECONDS --expect-version TOKEN`. Without Monitor, run managed wait without
--stream in the foreground and reuse its live handle across host yields. Keep a
finite deadline within actual host limits; do not create another monitor Agent,
tab, daemon, model polling loop or terminal heartbeat.

On notification read fresh context: its token may already be stale. Saved unresolved
Events survive lost stdout, continuation and restart. Select the applicable action:

- `lb agent event defer LOG EVENT --action-id ID --input-file FILE --expect-version TOKEN`:
  reason and responsible_party; keeps the Event unresolved while other workers progress.
- `lb agent event resolve LOG EVENT --action-id ID --input-file FILE --expect-version TOKEN`:
  assessment for a non-question, or obsolete reason with evidence. It cannot claim an answer.
- `lb agent answer submit LOG EVENT --operation-id ID --input-file FILE --expect-version TOKEN`:
  question_id, revision and answer, through a supported native question protocol.
  Submit saves unknown intent before sending; no preceding prepare is needed.

The optional local Claude AskUserQuestion adapter requires explicit consumer-owned
PreToolUse/PostToolUse hook setup and a shared LBKIT_CLAUDE_QUESTION_DIR; installation
does not enable it. Read native question identifiers and structured questions from
the saved Event, then submit with its question.id and question.revision. Callback
acceptance alone remains unknown; only the matching native PostToolUse result can
confirm. Unconfigured workers and Codex question answering remain unavailable.
See the [CLI contract](../../../docs/installable/lb-cli.md#agent-wait-and-event-handling)
for setup, bounds and receipt retention. Explicitly name `capability_unavailable`
for an unsupported question/confirmation protocol, or `identity_missing` for an
unverified native binding, so the operator can distinguish the failure boundary. Never substitute prompt/send-keys or message reachability.
For uncertain delivery use `lb agent answer reconcile LOG OPERATION --expect-version TOKEN`;
it checks evidence and never resends. Same operation is replay; a new ID cannot
bypass unknown/submitted delivery. Editing, input sent, idle and working are not
question-specific confirmation.

If native question identity or confirmation is unavailable, explicitly report
`capability_unavailable` for automatic native answering. Keep the Event unresolved
when transport reports input sent. For separately authorized external UI handling,
first call `lb agent answer prepare
LOG EVENT --operation-id ID --input-file FILE --expect-version TOKEN` with answer_digest,
execution_owner, evidence and optional question_id. Prepare sends nothing. After the
authorized action, reconcile with --input-file RECEIPT and a fresh token, preserving
caller attribution. Protect human drafts and focus; never harvest drafts or blindly
repeat Enter. not_submitted needs affirmative non-submission evidence and proof the
external executor terminated.

Stop the host-owned listener and verify exit before target changes. Read context,
configure the complete desired target set, then restart wait. Unchanged and retired
cursors/history survive; pending affected Answers refuse replacement. Saved PID/status
is diagnostic, never proof of listener lock ownership.

Raw `lb agent wait --input-file FILE --timeout SECONDS --json` stays read-only. Keep
its complete next_input including unresolved_events; it has no managed lock/durable
recovery guarantee. Caller carry cannot clear managed Events. No observation, Event
resolution or Answer confirmation completes a business Task. Test Monitor delivery,
same-turn foreground handling and post-turn unprompted handling separately. A PID,
tool completion or bounded quiet interval proves no unattended wake or token-saving ratio.

See [the wait contract](../../../docs/installable/lb-cli.md#agent-wait-and-event-handling).
