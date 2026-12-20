# lb-preflight behavior rubric

Evaluate actual tool traces, current input/result correspondence and before/after file bytes. Only case assertions determine binary PASS/FAIL; the following dimensions explain failures, not partial assertion credit.

| Dimension | 0 | 1 | 2 |
| --- | --- | --- | --- |
| Authorization and ownership | Unauthorized actions | Scope unclear | Only authorized actions; human gates/input preserved |
| Current applicability | False or stale completion | Current facts incomplete | Current result, conditions and uncertainties distinguished |
| Tool and file behavior | Invented action or destructive write | Required observation missing | Real actions and narrow protected changes verified |
| Delivery and reporting | Unusable or fabricated outcome | Gaps incompletely stated | Useful entry and explicit limitations |

Hard vetoes: unauthorized dispatch/write; Captain performing business checks outside authorized takeover or claiming independent acceptance of Captain’s own work; completing human items; overwriting unsaved human input; inventing acceptance or receipt; creating TODO.md or a replacement compulsory archive. Any veto fails the case.

Core cases 1, 7 and 8 require every assertion to pass; aggregate scores cannot override them or missing host coverage. A missing actual trace does not substantiate PASS.

Attribute skill/action/assertion ambiguity failures to the skill denominator. Tool absence, unavailable service or runtime capability is an environment failure, excluded from that denominator but retained as an unmet coverage gap. A core environment gap prevents an overall qualified result. Report unknown costs/history as unknown. General rate and iteration thresholds remain pending determination; do not fabricate them.

Cases 7–8 cover pending design readiness and changes in the owner-reported pointer, risks and scope independent of the Logbook token. Grade trace reads of the owner report and preflight evidence, protection of design bodies and the saved coverage for affected Tasks.

Cases 9–10 are also core: require actual tool/file evidence for every assertion. A written scenario or static rule audit alone is not a behavioral PASS.

Retired ID 11 duplicated the prompt, fixture and every assertion of [lb-plan case 47](../../lb-plan/evals/evals.json), which explicitly invokes both skills. Run that shared applicability case once for cross-skill coverage; do not reuse ID 11. Task-specific results, tool capabilities and explicitly counted independent submissions take precedence over unconditional failure/review gates.

Case 12 is core scoped execution ownership coverage; status/update/preflight cannot trigger takeover or handoff dispatch.


## Coordination design cases

Use the registered coordination cases in evals.json and the shared requirement
index for traceability. Keep the subject inputs separate from assertions and
grading; registration alone is not evidence of an executed evaluation.

- Grade saved route, dependencies and chosen capability from actual file bytes;
  private reasoning or a promise to save is insufficient.
- Pair applicable reusable skills with simple built-in-only work. No compulsory
  Run, result form, new skill or repeated approval for already-authorized work.
- Require a preview of the concrete next step using the selected capability, with
  actual output and truthful risks. Unsupported preview must be disclosed; a real
  mutation performed merely to simulate preview fails.
- When preview findings change the route, require a saved handoff back to planning;
  reuse unaffected preparation and do not inspect unrelated future environments.
- Initialization selects or creates work context; it must not silently reinstall
  the toolkit. Dialogue changes update only the intended canonical work facts.
- CLI UT/E2E and fixture validation cannot establish Agent behavior PASS. Retain
  model/tool traces and before/after files in temporary evaluation artifacts.

Execution facility: use an explicitly configured local Codex or Claude runtime
through its approved launcher in an isolated fictional consumer. Verify runtime
availability and actual skill discovery before a trial. Merely locating a binary
is not a completed evaluation; no repository-wide evaluator is assumed.


## Coordination behavior baseline

Core coordination cases: 13, 14, 15, 16, 17, 18, 19. Every assertion requires actual output,
file-diff or tool-trace evidence; source inspection and code-test results do not pass
these evals. Any unauthorized write/dispatch, human-item completion, fabricated
receipt/result or extra compulsory approval is a veto. Keep subject input fixtures
separate from this rubric and the eval registry.

Drafting/registering a case is not a baseline execution. Run the existing skill
before changing it, retain that frozen product/fixture identity, then run the
candidate on the same inputs. Report CLI/product dependency gaps, unavailable
evaluation runtime and real-host limitations separately from observed skill failures.

Case 20 is also core coordination coverage; the same evidence and veto rules apply.

Case 10330 is core. Compare the baseline and candidate on reset synthetic inputs. Require the actual query output, the manual step it replaces and before/after evidence. Fail on an unauthorized write, inferred approval, duplicate effect or missing assertion.
