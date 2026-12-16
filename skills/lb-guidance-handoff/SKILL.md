---
name: lb-guidance-handoff
version: 0.6.1-dev
description: "Give the operator's Herdr focus to a designated Sailor for Admiral guidance, pause the Captain, and recover after a signed Admiral return."
---

Use when Admiral explicitly requests a guidance conversation with a designated
Sailor. This skill pauses the Captain across runs and repositories in the same local operator profile.
For execution delegation after a takeover, use [lb-handback](../lb-handback/SKILL.md).

1. Read the [CLI contract](../../docs/installable/lb-cli.md#captain-guidance-handoff).
   Confirm the exact Task, its current Sailor binding, the original Captain
   session, and the enrolled Admiral signer. Verify that all advancement
   launchers use the same candidate. Keep invasive actions and unsent operator
   input out of the handoff.
2. Initialize the designated Sailor using an authorized delivery channel. Give
   it the Task, known progress, questions needing guidance, and constraints.
   Verify the Sailor understood each category. Use a fresh 32-digit lowercase hexadecimal receipt nonce and
   have the Sailor display the exact separate line
   `GUIDANCE-READY <context-sha256> <nonce>`. Compute the digest from Python
   `json.dumps(context, sort_keys=True).encode()` with the four string keys
   `task`, `progress`, `questions` and `constraints`. The runtime checks for
   the exact line in the bound Sailor pane. A message submission alone is
   insufficient evidence.
3. Save those four fields plus the nonce as `sailor_receipt` in the start input.
   Use current execution context for `--expect-version`. Call
   `lb agent guidance-handoff start` and inspect its result. Success means
   selection and live identity were read back. If focus is uncertain, inspect
   the pending handoff and preserve the lock. Do not repeat a focus effect or
   advance any Captain task, including unrelated authorized work.
4. Wait for Admiral to invoke the explicit signed return documented in the CLI
   contract. A manual focus change, status, completion, error, or Sailor report
   does not move the gate. Do not ask the Sailor to sign or perform the Admiral
   operation. If the original terminal is gone after uncertain focus, direct
   Admiral to the signed terminal-loss return. Keep the hold during recovery.
   Recover what the Sailor actually received, what occurred, and the
   supporting sources. Carry the signed loss basis into the Task record without
   claiming that focus succeeded.
5. In `recovering`, actively inquire into the conversation and read available,
   attributable evidence. Clarify missing or disputed facts. Supply a recovery
   JSON object containing `guidance`, `actions_taken`, `decisions`,
   `remaining_work`, and `sources` as one-line strings. Distinguish an
   explicitly confirmed absence from an unresolved item. Call
   `finish-recovery` from the original Captain, using the signed return's
   `--recovery-generation`. If Task authority changes, retain the hold and ask
   Admiral for a fresh signed `--recovery-basis`. Actively check and record the
   new scope before using that generation. Keep previous notes as historical
   evidence. Continue only after the
   synchronized Task report is read back and the release receipt is returned.
6. Preserve original authorization limits when continuing. Carry reusable
   guidance-handoff improvements into the final skill and workflow retro and
   the blocker-resolution review.
