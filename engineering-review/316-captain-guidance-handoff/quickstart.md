# Independent verification

Use disposable fictional workspaces with Captain Rowan and Sailors Mira and Jules. Give Rowan a second pre-authorized task in a separate run. Give a second Captain an independently authorized task. Pin the exact baseline, candidate, installed skill, model and runtime. External test ownership includes old/new CLI execution, synthetic real focus, and actual model behavior. Keep evidence outside the product repository.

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

Where dependencies are already available, validation can use an absolute path to an existing Python 3.11+ interpreter whose installed dependencies match the candidate's lock, running the absolute candidate `bin/lb` path. Confirm the candidate loader and build identity before behavior checks. A candidate-local `.venv` takes precedence in the launcher, so verify the effective interpreter as well. This design round does not run the product launcher.
