---
name: lb-guidance-handoff
version: 0.6.1-dev
description: "Open a local Herdr tab and initialize a Sailor for direct operator guidance on the current task."
---

Use when the operator requests a Sailor for guidance. Carry out the whole
handoff in that invocation. For execution delegation, use
[lb-handback](../lb-handback/SKILL.md).

1. Resolve the task, known progress, matters needing guidance and constraints.
   Use the authorized worktree and `lb --root ROOT config resolve --json`
   (with `--agent ID` for an explicit configured choice). Identify the expected
   native agent type and preserve the configured launcher command and argv.
   Stop before allocation if the task, launcher or native type is unclear.
2. From the calling Herdr pane, run `lb agent guidance-seat selection`.
   Use the reported calling workspace and keep the starting selection's
   workspace, tab and pane. For an explicitly selected local named session,
   put `--session SESSION` before each guidance-seat subcommand and pass the
   same selector to every native or proxied operation (`lb herdr -- --session SESSION ...`).
   Use a private temporary
   directory for the unedited creation receipt and context. Create one tab
   with `lb --root ROOT herdr -- tab create --workspace WORKSPACE --cwd WORKTREE --label guidance --no-focus > RECEIPT`.
   Run `lb agent guidance-seat check --receipt RECEIPT --cwd WORKTREE`.
   Use its verified pane from the receipt. Confirm the actual shell is ready
   and empty, then use `herdr pane run PANE COMMAND` there. Quote each
   launcher argv element for the launch shell and preserve configured
   wrappers. Use the configured shell and interactive mode if required
   (for example, `zsh -ic` for commands defined by interactive zsh startup).
3. Within a finite deadline, run the same `check` with `--agent TYPE`.
   The CLI verifies the receipt, live target, worktree, status and native ID
   directly. Use its reported blocker verbatim rather than reconstructing
   fields from native JSON. Read the printed viewport and confirm real,
   empty conversation input. A ready status alone is insufficient. If a
   check fails, you can read the original pane's visible output to diagnose
   a trust prompt, draft, busy input or dialog. Leave directory trust to the
   operator. On a timeout or trust prompt, give the directory and existing
   pane and say what to recheck once input becomes usable.

   If `check` reports a native ID, keep it for the context turn. If it
   reports omitted or null references and no ID, perform one neutral turn
   only for a Codex pane created and successfully launched by this
   invocation, with no previously observed native ID, prior turn or
   unresolved submission. After confirming empty usable input, call
   `lb agent guidance-seat turn --receipt RECEIPT --cwd WORKTREE --agent codex --input-token TOKEN`
   with the token from that check. The CLI generates the neutral prompt and
   matches the fresh assistant confirmation. Check the returned viewport
   for usable input and keep the new native ID and token. If the turn fails
   or remains uncertain, read back the original attempt. Never submit a
   second neutral turn to recover it. Keep the original receipt and its
   `RECEIPT.attempts` record together. An unresolved CLI attempt requires
   readback in the original pane before any further submission.
4. Save the four context fields in CONTEXT. After checking actual empty input
   on the same native ID, call
   `lb agent guidance-seat turn --receipt RECEIPT --cwd WORKTREE --agent TYPE --input-token TOKEN --native-id ID --context CONTEXT`.
   The CLI adds the wait instruction and confirmation marker. Read the
   returned assistant reply and verify it meaningfully acknowledges the task,
   known progress, matters needing guidance and constraints. Inspect the
   returned viewport for usable empty input. If any field is missing, name
   it and require acknowledgment before entry. A targeted follow-up through
   the same command is safe only after verifying the original reply and input
   and resolving any uncertain delivery. Read back the original attempt
   first. Keep the same native ID.
5. After all four confirmations and a usable input check, call
   `lb agent guidance-seat enter --receipt RECEIPT --cwd WORKTREE --agent TYPE --native-id ID --input-token TOKEN --start WORKSPACE TAB PANE`
   with the latest checked token and the three starting selection IDs.
   The CLI rechecks the target, reads selection immediately before any focus
   call, and verifies actual entry. If selection moved, it preserves the
   operator's focus and gives the manual target. Check the actual selection,
   verified target and usable input in the returned viewport. Herdr's snapshot and focus
   calls still allow a selection change between them. If automatic focus
   fails or is ambiguous, use `selection` and `check --native-id ID` for
   readback if needed. Report entry as unverified even if the same ready
   target offers a manual route. Recheck a manually selected target before
   confirming recovery. Never call `enter` after incomplete context.

End with three explicit results backed by observations.

- **Session readiness** gives the Sailor, worktree, native session, pane,
  terminal and actual input state. If neutral startup was needed, include
  the initial field observation and assistant confirmation.
- **Context handoff** gives the four fields acknowledged by the same Sailor,
  fresh reply evidence and its return to usable input.
- **Operator entry** gives the actual selected location and verified target,
  including the manual location when the operator moved focus. If the target
  disappeared after acknowledgment, report entry as unverified, give its
  last verified location and ask the operator to confirm absence and then
  explicitly authorize a fresh handoff. Wait for that authorization.

For each failed or unverified result, name where it stopped, the known
target details and a concrete safe next step. Mark unreached stages
unverified. Report completion and invite guidance only when all three
results have evidence.

A failed or ambiguous allocation, launch, prompt or focus stops further
mutations. Read back the affected resources and preserve them for inspection.
Avoid repeating an uncertain action or allocating a replacement on retry.
Continue an existing attempt only with verified creation ownership, matching
live identity and affirmative evidence that the next action is safe. A
similarly named tab or another execution Sailor cannot establish ownership.
Keep unrelated tabs, drafts, directory trust and persistent settings intact.

This entry provides a conversation surface. The signed CLI lifecycle applies
to [legacy guidance records](../../docs/installable/lb-cli.md#captain-guidance-handoff).

For an existing task use `lb task dispatch-check LOG TASK --json` for identity
evidence only. Check the observed native session, working directory and launcher.
Guidance alone authorizes no business assignment, binding, work package or send.
Preserve the hold and reconcile any unknown operation under its original ID.
