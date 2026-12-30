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

The durable inbox is explicit opt-in. With authorization, an original local
Herdr coordinator can use `lb agent monitoring start LOG --delivery inbox
--expect-version TOKEN --json` to start one detached listener. Read
`monitoring status` once to determine whether the current generation is ready.
`capability: durable_inbox` and `notification: manual` mean that Events will
be retained for human-triggered processing. They do not promise an automatic
turn. Use the [monitoring contract](../../../docs/installable/lb-cli.md#post-turn-monitoring-admission)
to give the bound execution seat the approved receipt shape and narrow write
entry point for the original operation.

On explicit recovery read `monitoring context`, reconcile original receipts
and any observation gap, then use `monitoring resume` with the current token
if the listener was lost. Never redispatch work because a subscription was
lost. Before reconfiguration, stop this inbox with `monitoring stop` and
verify it has exited. Stop leaves Events pending and does not stop a foreground
wait or settle work.

For an approved dedicated workspace, choose exactly one of
`tui-queue`, `orca-mail` or `orca-chat`. Follow the
[native wake contract](../../../docs/installable/lb-cli.md#native-wake-in-a-dedicated-local-workspace)
to enroll the native recipient under the existing signed Run term. For TUI,
register and start in the original turn before its final marker. For Orca,
pre-arm the exact chat from the Herdr coordinator, then register and finish
the marker from that chat. No additional signature or input is required after
the marker.
Do not reuse a foreground user's session, a terminal mail handle as an Orca
chat identity, or proof from an Orca execution seat. An unavailable gate
leaves Events pending. The producer must still publish each distinct
bound receipt even when the native status stays the same.

A native wake carries the durable locator. In the original returning turn,
use `monitoring wake-read` followed by `monitoring wake-action` for each
handled Event with fresh tokens. The latter records the real action for
latency evidence. A queue warning or mail ID is not that evidence. Reconcile
the original notice, or explicitly retire it for human recovery while
retaining the attempted outcome. A busy, draft or unavailable gate never
permits terminal input, transport switching, redispatch or repeated model
waits.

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

For separately authorized external UI handling, first call `lb agent answer prepare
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
