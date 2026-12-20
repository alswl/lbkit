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
   Take the tab, root pane and terminal IDs from the response and verify them
   against live metadata. Labels alone confer no ownership.
3. Use `herdr pane run` in that exact new shell pane with the configured
   command and arguments, quoting each argv element for the launch shell. Use
   the configured shell when supplied. For a command defined by interactive
   zsh startup, use the interactive shell mode (`zsh -ic` if an explicit
   shell invocation is needed). Keep configured wrappers intact. Read back
   the recognized agent, native session ID, terminal and working directory.
   Wait with a finite deadline for the Sailor to be ready for input.
4. Submit one initialization turn using `herdr agent prompt PANE TEXT --wait
   --timeout MS` to the verified agent. Include the task, progress, questions
   and constraints, and tell the Sailor to wait for the operator before doing
   work. Ask it to briefly restate those fields and print a fresh short
   acknowledgment marker on its own line. Read the Sailor's response with
   `herdr agent read PANE --source recent-unwrapped`. Verify the marker and
   restatement in the reply, distinct from the echoed prompt, and confirm
   the same native session is ready for input.
5. Recheck selection and identity before focusing. If selection has moved
   away from the starting selection, preserve the operator's new focus and
   report the initialized tab. Otherwise focus the Sailor with
   `herdr agent focus PANE` and read back the exact workspace, tab, pane and
   native session. Tell the operator where they can begin guiding the Sailor
   and end the invocation there.

A failed or ambiguous allocation, launch, prompt or focus is a stopping point
for mutations. Read back the affected resources, report the stage, known IDs
and evidence, and leave them available for inspection. Avoid repeating an
uncertain action or allocating a replacement on retry. Continue an existing
attempt only with verified ownership from its creation response, matching
live identity and affirmative evidence that the next effect is safe. A
similarly named tab or an existing execution Sailor is insufficient.
Keep unrelated tabs, drafts and global settings intact.

This entry provides a conversation surface. The signed CLI lifecycle applies
to [legacy guidance records](../../docs/installable/lb-cli.md#captain-guidance-handoff).

For an existing task use `lb task dispatch-check LOG TASK --json` for identity
evidence only. Check the observed native session, working directory and launcher.
Guidance alone authorizes no business assignment, binding, work package or send.
Preserve the hold and reconcile any unknown operation under its original ID.
