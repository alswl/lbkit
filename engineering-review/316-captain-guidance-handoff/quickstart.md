# Independent verification

Use disposable fictional workspaces with Captain Rowan and Sailors Mira and Jules. Give Rowan a second pre-authorized task in a separate run and independent Git root under the same disposable operator profile. Give a second Captain an independently authorized task. Pin the exact baseline, candidate, installed skill, model and runtime. External test ownership includes old/new CLI execution, synthetic real focus, and actual model behavior. Keep evidence outside the product repository.

| Case | Required evidence |
| --- | --- |
| Baseline | Compare identical fixture inputs and preserve actual CLI outputs. The supplied baseline is `b2824ca3daf99c03221e72e9f261669707a777b8`. Check its negative command surface independently of candidate assertions. |
| Initialize and focus | Mira reads back the task, progress, open guidance and constraints before the direct focus effect. Host readback identifies Mira's foreground pane and live session. Wrong identity, failed preparation, and uncertain focus never produce success. |
| Cross-run hold | Attempts on the handoff task and an unrelated already-authorized task fail without advancing effects. Cover fresh processes, concurrent admission, legacy and Task routes, and a second Captain control. |
| Non-release events | Manual focus switches, progress, completion, errors, repeated skill invocation, and process restart preserve the gate. |
| Return authority | Reject wrong operator, forged ordinary messages, and a return for a stale or different handoff. A valid explicit return opens recovery with the gate still held. |
| Inquiry and readback | Real skill trace shows active inquiry and all four categories. Verify Markdown and projected task readback before release. Inject write and sync failure, stale generation, and process interruption around the report and release boundaries. A valid retry releases once. |
| Post-release | Verify existing permissions still gate resumed work. Confirm reusable findings go to final skill/workflow retro and blocker-resolution review. Check the existing handback flow separately. |

Require direct runtime evidence for focus and action order. Exit codes, mock receipts, and prompt text alone cannot certify those assertions. Capture actual command identity and traces, authoritative readback, and wrong-path side effects.

Where dependencies are already available, validation can use an absolute path to an existing Python 3.11+ interpreter whose installed dependencies match the candidate's lock, running the absolute candidate `bin/lb` path. Confirm the candidate loader and build identity before behavior checks. A candidate-local `.venv` takes precedence in the launcher, so verify the effective interpreter as well. Use a dependency-matched interpreter without creating or synchronizing an environment.

## Black-box setup and entry points

Create two independent Git roots, a disposable account with its own private home, and a uniquely
named Herdr service using a dedicated PTY and configuration under the scratch
directory. Both roots use the same operating system account and service.
Changing a subprocess's `HOME` must leave the account-home registry in effect.
For an isolated local harness that cannot create another OS account, inject
the account-home lookup in a test-only launcher. Keep that launcher out of
production and preserve the actual Herdr protocol and process checks. Keep
the Home, Git roots, service socket, test signing key, and evidence separate
from the operator's usual environment. Do not use a real signing key or
existing workspace. Register distinct native fixture sessions for the Captain,
the designated Sailor, and a second Captain. Verify `agent get` contains a
native session ID and run Captain commands as descendants of its actual pane
shell. A pane ID assigned in a test JSON file does not establish caller
identity.

Create and sync a fictional Task in each root. In root A, assign the bound
Task and bind its current execution to the verified Sailor using
`lb task assign` and `lb task bind-execution`. Use the execution version token
from `lb log execution context LOG --json` and each succeeding write.
The approved test operator enrolls a disposable public signing key as
principal `admiral` in `~/.lbkit-guidance/lb-guidance-admiral-signers`.
The directory is private to that disposable profile.

Use these entry points with `lb` resolved to the pinned candidate.

```sh
lb agent guidance-handoff start LOG --root ROOT_A --task-id TASK_ID --binding-id BINDING_ID --expect-version EXECUTION_TOKEN --input-file INIT_JSON --json
lb agent guidance-handoff inspect --json
lb agent guidance-handoff challenge HANDOFF_ID > return.challenge
ssh-keygen -Y sign -f TEST_OPERATOR_KEY -n lbkit-guidance-return return.challenge
lb agent guidance-handoff return HANDOFF_ID --root ROOT_B --signature-file return.challenge.sig --json
lb agent guidance-handoff finish-recovery HANDOFF_ID --root ROOT_B --input-file RECOVERY_JSON --json
```

Put the signature and recovery JSON in root B for this test. The initialization
JSON has string fields `task`, `progress`, `questions`, `constraints` and
`sailor_receipt`. Following initialization the Sailor displays exactly
`GUIDANCE-READY <sha256> <nonce>`, using the 32-digit lowercase hexadecimal
nonce and the SHA-256 of Python `json.dumps(context, sort_keys=True).encode()`
over the other four fields. The recovery JSON has string fields `guidance`,
`actions_taken`, `decisions`, `remaining_work` and `sources`. Verify it is
written to the original Task in root A and the synchronized readback is
visible before a new advancing command succeeds in root B.


For a terminal lost after uncertain focus, obtain and sign a challenge with
`challenge HANDOFF_ID --focus-loss-basis "Observed original terminal close"`.
Pass the exact same basis on `return`. Verify the original terminal is absent,
the hold remains during recovery, and the signed basis appears in the Task
report. Exercise a wrong signed basis, an original terminal that is still
present, and an unavailable service as refusal cases.

Start an indexed send in the second root, leave its original journal outcome
unknown, and verify that a handoff from the first root refuses. Verify that
the previous effect is reconciled before retry, and use a second Captain as
the isolation control. Inject a failure after registry replacement and before
directory sync. A visible release cannot be used while directory durability
is unverified. Repeat the original report after storage returns and check that
one Task record remains.


## Verify stale recovery after a binding or authority change

Start and sign a normal return for a bound Task in root A. While it is
`recovering`, use a separate verified Captain process to call
`lb task bind-execution LOG TASK_ID --input-file REPLACEMENT_BINDING_JSON --expect-execution-version TOKEN --json`
with a different Herdr pane and native session. Confirm `lb task show LOG TASK_ID --json`
reports the new binding. An attempt by the original Captain to finish the old
generation from root B must exit 4 before release. An advancement attempt in
root B must still exit 4. Repeat with `lb task unassign` or a changed execution
authorization after a challenge is signed. That signature must fail against
the updated authority.

From root B, prepare a fresh signed recovery generation using the same
one-line basis on both commands:

```sh
lb agent guidance-handoff challenge HANDOFF_ID --recovery-basis BASIS > renewed.challenge
ssh-keygen -Y sign -f TEST_OPERATOR_KEY -n lbkit-guidance-return renewed.challenge
lb agent guidance-handoff return HANDOFF_ID --root ROOT_B --signature-file renewed.challenge.sig --recovery-basis BASIS --json
lb agent guidance-handoff finish-recovery HANDOFF_ID --root ROOT_B --input-file FRESH_REPORT_JSON --recovery-generation NEW_GENERATION --json
```

Before the final command, replay the earlier signature and try the old
generation or omit the generation option. Verify each is refused. Reconcile
the replacement Sailor or the unassigned Task as applicable. Verify the new
report is present and synced on the original Task in root A before root B
can advance. A second valid control leaves authority unchanged and completes
generation 1 without a renewed signature.

For the publication race, pause recovery after its Task note has synced and
before its final Run writer is acquired. Commit a rebind or revocation from
another Captain, then let recovery continue. The old generation's note can
remain as historical evidence, and release must be refused. A renewed signed
generation must recover successfully without rewriting that history.
