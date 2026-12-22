---
name: lb-guidance-handoff
version: 0.6.1-dev
description: "Open a local Herdr tab and initialize a Sailor for direct operator guidance on the current task."
---

Use when the operator requests a Sailor for guidance. Carry out the whole
handoff in that invocation. For execution delegation, use
[lb-handback](../lb-handback/SKILL.md).

1. Resolve the current task, known progress, questions for the operator, and
   applicable constraints from the conversation and current task evidence. Use
   the authorized worktree and host configuration. Read
   `lb --root ROOT config resolve --json` for the configured agent (use
   `--agent ID` for an explicit configured choice) and preserve its
   `launcher.command` and `launcher.args`. If the launcher or task cannot be
   identified, report the blocker before creating a tab.
2. Verify the calling pane and its workspace on the local Herdr server. Use
   the inherited Herdr context, including the socket and any named session.
   Read installed Herdr guidance for native operations. Record the currently
   selected workspace, tab and pane using `herdr api snapshot`. Create one tab
   in the calling workspace using
   `lb --root ROOT herdr -- tab create --workspace WORKSPACE --cwd WORKTREE --label guidance --no-focus`.
   Inspect the successful raw creation receipt. Require `result.tab.tab_id`
   and `result.root_pane` with nonempty `workspace_id`, `tab_id`, `pane_id`
   and `terminal_id`. Check the requested workspace, agreement between the
   tab and root pane, and any workspace ID on the tab. Verify the receipt's
   IDs against live pane metadata before launch. If a receipt field is
   missing, invalid or mismatched, name its exact path and stop before launch.
   A pane ID or label alone does not establish ownership.
3. Use `herdr pane run` in that exact new shell pane with the configured
   command and arguments, quoting each argv element for the launch shell. Use
   the configured shell when supplied. For a command defined by interactive
   zsh startup, use the interactive shell mode (`zsh -ic` if an explicit
   shell invocation is needed). Keep configured wrappers intact. On the same
   inherited Herdr server, run `herdr pane get PANE` and
   `herdr agent get PANE` with the exact created pane ID. Check that both
   reads succeed and inspect the live JSON records at `result.pane` and
   `result.agent`. In each raw object independently require and check
   `workspace_id`, `tab_id`, `pane_id`, `terminal_id`, `agent` and `cwd`
   against the verified launch target. Check `foreground_cwd` against the
   worktree when available and verify actual foreground input below. For
   each defect name the exact record and missing, invalid or mismatched
   field. Before reporting a field missing, recheck the exact key and
   value at its full path in the same raw object. Distinguish an absent
   key from a present null or invalid value. Check native references
   independently of other fields. A path-only `result.agent.agent_session`
   blocks startup on that reference. Check `result.agent.terminal_id`
   directly regardless of reference kind. Never fill a creation, pane or
   agent field from another record, query arguments or an expected value.
   Stop before the next mutation if any required check fails.
   Use `herdr pane read PANE --source visible` to check actual usable
   conversation input within a finite deadline. An idle status alone is
   insufficient.
   If startup stops at a directory trust prompt, leave the decision to the
   operator. Report the directory and created tab and pane so the operator can
   inspect the prompt and decide whether to trust that directory. On a timeout,
   give the same inspection location and the observed blocker, if known.
   Resume at the readiness check once the existing Sailor can accept input.

   A freshly launched Codex may have usable input before Herdr has a native
   ID to report. In otherwise valid live records, the optional
   `agent_session` field may be omitted or explicitly null. Inspect field
   presence on the validated record (for example, with
   `has("agent_session")`); a projected `.agent_session` value of null
   alone cannot distinguish omission, explicit null or an invalid record.
   Check any native references in both records, including flat `session_id`
   or `agent_session_id` values if exposed. A native `agent_session` ID
   has `kind: "id"`, a nonempty `value` and `source`, and a matching
   `agent`. A flat ID may be omitted or null. Any non-null flat ID must
   be a nonempty string. A failed read, incomplete target metadata,
   malformed reference, path-only reference or conflicting identities
   blocks both prompt paths, even alongside a valid ID. Report the record
   and field involved and the existing pane to recheck. Proceed directly
   to context only after all records and references pass and at least one
   matching native ID is present.

   When both live records have no native session reference or flat ID,
   allow one neutral startup turn only in the Codex pane created and
   successfully launched by this invocation and only if no native ID has
   previously been observed for it. Immediately before sending,
   verify the creation IDs and live server, workspace, tab, pane, terminal,
   agent type and worktree still match. Verify an empty, usable input and
   that no prior turn, unresolved operation, draft, dialog or identity
   conflict is present. If any of these facts is ambiguous, stop and inspect.

   Generate a fresh random number independently of the task, target and
   machine metadata (for example, `secrets.token_hex(8)` in Python). Form the
   marker as the literal `READY-` followed by 16 random lowercase hexadecimal
   digits. Check that it is absent from prior output. Never derive or copy
   words or values from titles, task IDs, paths, agent identifiers, hostnames
   or other task, target or machine data into the marker or the message.
   Use `herdr agent prompt PANE TEXT --wait --timeout MS` with the fixed text
   `Reply with only MARKER on its own line, then wait.`, replacing only
   `MARKER`. Read the new assistant reply using
   `herdr agent read PANE --source recent-unwrapped` and distinguish the
   standalone marker from the sent prompt or a draft. Repeat the pane and
   agent reads and the same per-record checks on that target. Verify a
   nonempty native session ID and usable input. Pin that ID for context handoff and entry.
   If the turn fails, is uncertain, or any evidence is missing or conflicts,
   stop before context submission or focus. Report the known target, the
   startup evidence and what to recheck in that pane. Say whether the
   metadata was unreadable, the native reference was omitted or null, or an
   observed reference was invalid or conflicting. Report whether the
   neutral turn was attempted and what its readback established. Reconcile
   the original attempt by readback and never submit another neutral turn
   to recover it.
4. Confirm the verified native ID and usable input immediately before
   submitting one context turn using `herdr agent prompt PANE TEXT --wait
   --timeout MS` to the verified agent. Include the task, progress, questions
   and constraints, and tell the Sailor to wait for the operator before doing
   work. Ask it to briefly restate those fields and print a fresh short
   acknowledgment marker on its own line. Read the Sailor's response with
   `herdr agent read PANE --source recent-unwrapped`. Verify the marker and
   restatement in the reply, distinct from the echoed prompt, and confirm
   the same native session is ready for input again. If a field is missing,
   identify it and advise completing the acknowledgment before guidance.
   Read the existing reply first when delivery is uncertain. A targeted
   follow-up for the missing fields is safe only when the original reply and
   current input readiness are verified and no delivery remains uncertain.
   If the reply is absent or the Sailor is still busy, give the existing
   pane and advise re-reading the reply and input state there before any
   further submission. Continue to entry only after both checks pass.
5. Verify the target's identity and usable input, then read back the current
   selection with `herdr api snapshot` as the last check immediately before
   any focus call. If the read fails or selection is ambiguous, leave focus
   alone, report entry as unverified and apply the recovery below. If
   selection has moved away from the starting selection, preserve the
   operator's new focus and verify that the target still has the same
   native identity and is ready for input. Read back the current selection and give the operator the
   verified workspace, tab and pane to enter manually. This satisfies entry
   when the target remains verified and reachable. If the target cannot be
   verified, apply the recovery below. If selection has stayed at its
   starting location, focus the Sailor with `herdr agent focus PANE`
   immediately, with no intervening inspection or other work. Herdr's
   snapshot and focus are separate operations. Selection can still change
   between them. Read back the actual workspace, tab, pane and native
   session. If focus fails or cannot be verified, inspect selection and
   target identity. Give a manual entry if the same ready target still
   exists, and report that automatic entry was unverified or failed. If the target disappeared, give its last verified
   location and advise confirming its absence before asking the operator to
   authorize a fresh handoff. If target identity is ambiguous, give the last
   verified IDs and advise reconciling them against live metadata before
   entering or retrying. Never focus after incomplete context.

End with three explicit results, each with the observed evidence available:

- **Session readiness** reports the verified Sailor, worktree, native session,
  pane and terminal, and input state. If neutral startup was needed,
  include the initial field observation and the reply evidence.
- **Context handoff** reports which of the four fields the same Sailor
  acknowledged, the reply evidence and whether it returned to input.
- **Operator entry** reports the actual selected location and verified target,
  including the manual entry location when the operator moved focus.
   If the target disappeared after acknowledgment, report entry as
   unverified, give the last verified location, and tell the operator to
   confirm the original target is gone. Explicitly request authorization
   for a fresh handoff once absence is confirmed. Wait for that
   authorization before creating a replacement.

For each failed or unverified result, say where the handoff stopped, give the
known target details and a concrete safe next step. Mark stages that were not
reached as unverified. Report completion and invite guidance only when all
three results have evidence. A failed or ambiguous automatic focus attempt
leaves entry unverified for this invocation, even if a safe manual route can
be offered. Recheck a manually selected target before confirming that recovery.

A failed or ambiguous allocation, launch, prompt or focus is a stopping point
for mutations. Read back the affected resources, report the stage, known IDs
and evidence, and leave them available for inspection. Avoid repeating an
uncertain action or allocating a replacement on retry. Continue an existing
attempt only with verified ownership from its creation response, matching
live identity and affirmative evidence that the next effect is safe. A
similarly named tab or an existing execution Sailor is insufficient.
Keep unrelated tabs, drafts, directory trust and persistent settings intact.

This entry provides a conversation surface. The signed CLI lifecycle applies
to [legacy guidance records](../../docs/installable/lb-cli.md#captain-guidance-handoff).

For an existing task use `lb task dispatch-check LOG TASK --json` for identity
evidence only. Check the observed native session, working directory and launcher.
Guidance alone authorizes no business assignment, binding, work package or send.
Preserve the hold and reconcile any unknown operation under its original ID.
