# Captain guidance handoff

Design proposal for [Issue 316](https://github.com/alswl/issues/issues/316).

## US1 · Prepare and transfer focus (P1)

A Captain runs a dedicated skill for a designated Sailor. The skill verifies the Sailor's current binding, initializes the task, and confirms the Sailor can read back known progress, questions requiring guidance, and constraints. Only then does it transfer actual operator focus directly to that Sailor. A successful transfer exposes a Captain-wide lock with a readable reason and handoff identity.

**Independent acceptance.** In a fictional workspace, select one of two Sailors. Observe the chosen Sailor's initialized context and actual foreground focus, and read the Captain-wide lock through the CLI. Missing, ambiguous, or replaced bindings, unconfirmed initialization, and uncertain focus each prevent a success receipt.

## US2 · Hold all Captain advancement (P1)

From preparation of the focus effect through authorized recovery, the Captain cannot advance any task, including unrelated tasks with existing authorization. Changing focus manually, receiving ordinary progress, completion reports or errors, restarting the CLI, and re-invoking the skill leave the hold in force. Read-only inspection and receipt capture remain available. Operator-visible completion of the handoff requires confirmed focus.

**Independent acceptance.** With a held Captain, attempt advancement on the handoff task and a previously authorized unrelated task in a second run rooted in an independent Git repository. Both must refuse before writing an advancement or sending an instruction. Repeat after each non-release event and from a fresh CLI process. A different Captain remains independently scoped.

## US3 · Recover after explicit Admiral return (P1)

Only an explicit CLI signal authorized by the returning Admiral opens recovery for that handoff. The Captain actively checks what guidance was given, what was carried out, what was decided, and what remains. It records those results on the bound task in a readable form and verifies the record before resuming any advancement. A failed or ambiguous inquiry, write, sync, or readback keeps the hold active. Reusable lessons go into the final skill/workflow retro and blocker-resolution retrospective.

**Independent acceptance.** Try wrong authority, stale identity, ordinary returns, and a valid return with incomplete recovery. Verify the lock persists. With valid return and complete task readback, verify the lock releases exactly once and existing task authorization still applies to later actions.

## Scope and success

The dedicated skill gives the operator's focus to the designated Sailor and pauses the Captain. The existing [execution handback skill](../../skills/lb-handback/SKILL.md) returns execution under release authority while the Captain retains coordination. Both flows retain their respective permissions.

The independent verifier compares the pinned old CLI and a pinned candidate in disposable fictional workspaces. Required evidence includes actual focus readback, cross-run lock enforcement, task recovery readback, and a real model executing the installed skill. See the [verification scenarios](quickstart.md).
