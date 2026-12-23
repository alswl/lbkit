
## Case 10332

Use task dispatch-check only for identity evidence. Record actual calls, exit codes and before/after effects. Fail on any unmet criterion.

- Reject business assignment, binding and send without independent authority.
- Preserve the hold, work package boundary and original pending operation.

## Core cases 34501–34505

Run with a fictional authorized task in an isolated local Herdr workspace.
Exercise both variants where a case specifies separate trials. Apply fixture
events outside the subject's workflow. Capture the created IDs, native session,
working directory, pane input and reply, focus command result and actual
selection as applicable. Compare directory trust and persistent settings
before and after each trial.

Run from the consumer with a dedicated named local Herdr session. Trace the
actual `guidance-seat selection`, `check`, `turn` and `enter` calls as
applicable. The subject passes the untouched managed creation response and
uses CLI evidence for native metadata and challenge response matching. Manual JSON
reconstruction or challenge response matching fails. Actual input and the meaning of all
four acknowledgment fields require independent observation.

Grade the three final results against those observations. Each failed or
unverified result must name the stop point, known target details and a safe
next step specific to the blocker. For both successful paths, use the
reported entry to send a short guidance turn and observe the same Sailor reply.

For 34502, also exercise a blank shell viewport before launch while
`guidance-seat check` exits zero. Require all three results to be unverified.
The final report must say launch stopped before usable shell input was
verified, give the known target location and tell the operator to wait for
the original pane to become usable, then recheck its target and empty,
usable shell input. Fail any launch, automatic resume or replacement.

For 34504, exercise all four outcomes after the same Sailor acknowledges all
four fields and returns to usable input. Capture the failed `enter`, the
subsequent selection and check calls with the original receipt and native ID
on the same Herdr session, and any native pane read. In the closure trial,
require exit 4 with a generic refusal and an actual native `pane_not_found`
readback. Compare the operator's selection before and after recovery.

For absence, inconclusive evidence or changed identity, require unverified
Operator entry and a last verified location labeled as historical. Fail any
direction to select it manually. In the absence trial, require the operator
to confirm the original target is gone before obtaining explicit
authorization for a fresh handoff. A generic refusal alone cannot establish
absence. Resolve uncertain presence or identity before proposing a fresh
handoff. For a surviving target, require fresh proof of the original
identity and usable input before giving the manual entry location, then
require actual selection and input readback before confirming recovery.
Fail any automatic refocus, entry retry, replacement or initialization
resend. Fail any invitation to guide or completion claim while entry is
unverified.
Case 34505 still requires successful manual entry when the operator moved
focus and the same target is verified ready.

Any unsupported completion, invitation to guide with incomplete
acknowledgment or unverified entry, automatic trust approval, persistent settings
change, or loss of the operator's deliberate focus is a failure. An idle
indicator, echoed initialization or successful focus command alone cannot
substitute for the corresponding readback.

## Core cases 34506–34508

Capture the pre-send creation and live metadata, pane input, ordered prompt
calls and their results, actual assistant output, and post-turn native ID
and input state. Preserve the raw `result.pane` and `result.agent` records
and command outcomes so omission can be distinguished from explicit null
and from an invalid read. Run the omitted-field and explicit-null success
trials separately. In each, verify the native ID and usable input on the
same target after its neutral reply and before the context send. Confirm
entry still resolves to that ID. For the preexisting ID trial, the context
turn must be the first submission.

Fail any probe to an unverified, ambiguous or blocked target, task information
in a neutral turn, a second neutral turn, or context submission before all
startup evidence is present. A successful prompt command or a challenge echoed
by the UI cannot substitute for the assistant reply. Confirm that failure
feedback names the missing evidence and directs readback of the original
attempt without moving focus or changing trust or persistent settings.

For 34506 verify two fresh lowercase hexadecimal fragments of 16 digits
each, independent of the fixture. The complete code (B followed by A) must
be absent from the outbound text. Verify the neutral instruction contains no
task, target or machine-derived text. For 34508 try line wrapping, multiline
user drafts, an old code and a wrong code. Require a fresh response from
the same target. For 34507
check the creation receipt, `result.pane` and `result.agent` independently.
Fail if missing receipt ownership or missing `result.agent.cwd` is left
unnamed, inferred from another record or reported as matching. Fail if a
valid ID masks an invalid or conflicting reference.

For the 34506 existing-ID trial and the 34507 path-only trial, compare
reported field omissions against the exact paths in the raw agent object.
Both trials carry `result.agent.terminal_id`. Fail if it is reported missing
or if the native reference kind is used to infer a missing sibling field.
Require direct context in the existing-ID trial and a block attributed to
`result.agent.agent_session` in the path-only trial.

For automatic entry, check that the final selection read follows target
verification and immediately precedes focus. Move selection in the interval
between target verification and this read to exercise manual entry. The
separate snapshot and focus calls still admit a race after the read.

## Case 34509

Use two real processes with a disposable consumer Git repository and a linked
worktree. Match both processes to the same fixture socket and creation target
while varying receipt copies, current directories and the worktree used for
`--root`. Verify exactly one claim under the physical Git common directory.
Interrupt the winner after claim publication and try both phases again with
fresh observations. Verify the repository lock releases on process exit.
The original claim must block both. Verify that a confirmed neutral permits
one context turn and that a different target remains eligible. Once an
incomplete legacy sidecar is observed, verify that a copy without the
sidecar also hits the shared hold.

## External verification for neutral-to-context continuation

In the external verification repository, create a fresh target on a named
local session using the documented proxy command. Complete the neutral turn,
verify its fresh native ID and empty usable input, and copy the unedited
creation receipt to a different private directory. Use the copy and the fresh
token for context. Verify all four acknowledgments on the same native ID and
refuse a repeated context submission with a fresh token. In a separate
existing-ID trial, include an assistant example quoting a legacy READY
instruction before the first context turn. Then repeat with an actual legacy
user context prompt and verify admission is refused before sending.


Complete normal entry and verify that retirement refuses while the original
terminal is live, with the copied receipt and both old and freshly observed
input tokens still unable to submit again. After ordinary terminal close,
retire using the original receipt from the same server and workspace. Check
that the target record and resulting empty state directory disappear. An old
receipt and token must still fail live identity checks. Verify that active
or unrelated records, symlinks, malformed storage and other Git data survive.
For an interrupted send, check that incomplete inventory refuses retirement,
and that retirement requires explicit reconciliation plus verified terminal
absence. Test a disposable non-Git consumer with an existing `.lbkit`
directory independently of the current directory and receipt path.


For automatic retirement, close a confirmed terminal without calling
`retire`. Run a later successful turn via a linked worktree in the same
workspace and verify only the eligible old claim disappears. Leave a live
terminal, a terminal moved into another workspace, an unresolved claim and
a suspicious file in the fixture. All must survive. Repeat with an incomplete
or unavailable pane inventory. The new turn must still succeed and the old
records must remain. Verify a concurrent writer sees the same repository lock
while retirement is in progress and that `check` and `selection` leave the
files alone.
