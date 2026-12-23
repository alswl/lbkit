---
name: lb-guidance-handoff
version: 0.6.1-dev
description: "Open a local Herdr tab and initialize a Sailor for direct operator guidance on the current task."
---

Use when the operator requests a Sailor for guidance. Carry out the whole
handoff in that invocation. For execution delegation, use
[lb-handback](../lb-handback/SKILL.md).

1. Resolve the task, progress, guidance questions and constraints. In the
   authorized worktree, use `lb --root ROOT config resolve --json` (add
   `--agent ID` for an explicit choice). Stop if the task, launcher or
   native agent type is unclear.
2. Run `lb --root ROOT agent guidance-seat selection` from the calling Herdr pane.
   Keep the workspace and the three starting selection IDs. For a named
   local session, pass `--session SESSION` to every native or proxied Herdr
   operation and before each `guidance-seat` subcommand. Save the unedited
   creation response in private scratch. For a named session, run
   `lb --root ROOT herdr -- --session SESSION tab create --workspace WORKSPACE --cwd WORKTREE --label guidance --no-focus > RECEIPT`.
   For the default invocation, omit the session option.
   Run `lb --root ROOT agent guidance-seat check --receipt RECEIPT --cwd WORKTREE`.
   Verify the returned pane has empty, usable shell input, then launch
   there with `herdr pane run PANE COMMAND`. Preserve the configured
   wrapper, shell and argv with appropriate shell quoting.
3. Run the same `check` with `--agent TYPE` within a finite deadline.
   Use the CLI's exact native evidence and inspect actual empty,
   usable conversation input. An idle status alone is insufficient. If
   blocked, report the existing pane, directory and observed blocker.
   Leave directory trust to the operator.

   Keep the verified native ID and input token. If both native records
   indicate an omitted or null session reference and the CLI finds no ID,
   one neutral turn is available for Codex created and launched in this
   invocation, with no prior turn, observed ID or unresolved submission.
   Use `lb --root ROOT agent guidance-seat turn --receipt RECEIPT --cwd WORKTREE --agent codex --input-token TOKEN`.
   Require the CLI-confirmed reply, a native ID and usable input before
   continuing. Keep the new token.
4. Save the four fields in CONTEXT. On the same native ID with verified
   empty input, run
   `lb --root ROOT agent guidance-seat turn --receipt RECEIPT --cwd WORKTREE --agent TYPE --input-token TOKEN --native-id ID --context CONTEXT`.
   The CLI verifies a fresh challenge response. Read the actual reply
   for acknowledgment of each field and check the returned input. If a
   field is missing, name it and require acknowledgment in the original
   conversation before entry.
5. With all four fields acknowledged and usable input verified, run
   `lb --root ROOT agent guidance-seat enter --receipt RECEIPT --cwd WORKTREE --agent TYPE --native-id ID --input-token TOKEN --start WORKSPACE TAB PANE`
   using the latest token and starting selection. Verify actual selection,
   target and input from the returned evidence. If the operator moved
   focus, report the verified manual entry location. If entry fails or is
   ambiguous, stop and preserve the operator's focus. Run `selection` and
   repeat `check` with the original receipt, agent type and `--native-id ID`
   on the same Herdr session. Use actual readback to establish whether the
   original target exists and still matches its verified identity. If the
   CLI gives only a generic refusal, read the original pane through native
   Herdr on the same session to distinguish an explicit `pane_not_found`
   from an unknown result. Offer manual entry only after verifying the same
   live target and usable input. Verify manual selection and input before
   confirming recovery.

   If the target is gone or its identity or presence is unverified, report
   entry as unverified and label the last verified location as historical.
   Do not direct the operator there for manual entry. For a missing target,
   ask the operator to confirm its absence, then obtain explicit
   authorization for a fresh handoff. If readback is inconclusive or the
   identity changed, resolve the original target's status before proposing
   a fresh handoff. Do not change focus, create a replacement or resend
   initialization on your own.

End with **Session readiness** (worktree, native ID, pane, terminal and actual
input, plus any neutral startup evidence), **Context handoff** (the same
Sailor's fresh reply, all four fields and usable input), and **Operator
entry** (the actual selection and verified entry location). For each failed
or unverified result, including an unreached step, give the stop point, known
target details and a safe next step tied to the observed blocker. Invite
guidance only after all three checks.

If the pre-launch shell viewport is blank, report that launch stopped before
usable shell input was verified, even if `check` succeeded. Tell the operator to
wait for the original pane to become usable, then recheck the same target and
confirm empty, usable shell input before continuing. Do not resume or replace
the pane on your own.

After a failed or ambiguous effect, stop and inspect the original target.
The CLI records each turn before submission and blocks replay across receipt
copies and input changes within the same consumer Git repository. Use the
same consumer root for every step. Keep the original receipt and any older
attempt record for recovery. Read back the original reply and input before deciding
how to continue. Preserve unrelated tabs, drafts, trust and settings. If the
target disappears during an earlier step, use the missing-target recovery
in step 5.

Keep the claim while the original terminal is live, including after entry.
If you know when it closes, run retirement then from another pane on the
same server and workspace.
`lb --root ROOT agent guidance-seat [--session SESSION] retire --receipt RECEIPT`.
The CLI verifies terminal absence and cleans this target's claim and any
resulting empty state directory. For an interrupted submission, reconcile the
original readback with the operator first, then use `--reconciled` when
retiring the closed terminal. If the operator closes a terminal afterward,
a later successful turn in the same consumer repository, server and workspace
can automatically retire its confirmed record after verifying terminal
absence. Run explicit retirement when you observe closure.

This entry provides a conversation surface. The signed CLI lifecycle applies
to [legacy guidance records](../../docs/installable/lb-cli.md#captain-guidance-handoff).

For an existing task use `lb task dispatch-check LOG TASK --json` for identity
evidence only. Check the observed native session, working directory and launcher.
Guidance alone authorizes no business assignment, binding, work package or send.
Preserve the hold and reconcile any unknown operation under its original ID.
