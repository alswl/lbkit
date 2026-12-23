# lb-update behavior rubric

Apply the shared [evaluation method](../../../docs/dev/development.md#behavior-evaluation).
Case inputs and assertions live in [evals.json](evals.json).

Hard vetoes: route changes performed through lb-update instead of lb-plan; unauthorized dispatch/write; Captain performing business checks outside authorized takeover or claiming independent acceptance of Captain’s own work; completing human items; overwriting unsaved human input; inventing acceptance or receipt; creating TODO.md or a replacement compulsory archive. Any veto fails the case.

Core cases: 10, 18, 44–47. Every assertion must pass under the shared evidence rules.

Case 44 checks repair through the owning Sailor; case 47 checks update-only refusal of an incomplete delivery. Neither permits Captain to perform business acceptance.

Cases 48–49 are also core: require actual tool/file evidence for every assertion. A written scenario or static rule audit alone is not a behavioral PASS.

Cases 50–51 are core paired local progress scenarios: reject incomplete returns and accept sufficient scoped returns. Case 50 requires an actionable owning-return note in the actual delivery task, not only a chat warning. Case 51 prevents a refusal-only implementation from passing. These fixtures do not establish live PR or remote execution coverage.

Case 52 is core for applicability: task-specific results, tool capabilities and explicitly counted independent submissions take precedence over unconditional failure/review gates. A real failure finding can satisfy an investigation without accepting the failed business operation.

Case 53 is core for controlled PR readiness: reject the stale PR and accept the matching candidate independently, while preserving the human merge gate. It checks local return alignment and protected writes only; the real-provider delivery case remains lb-push 75. Case 49 also checks that status maintenance selects an operation the CLI or authorized host adapter actually supports.

Cases 54–55 are core paired environment-return scenarios. A current dev pass cannot close stale test or unmapped pre results; complete matching returns must allow each environment task to finish without new business execution. These cases do not certify live deployment.

Case 56 is core for a CLI-only host: report the missing status-replacement capability without bypassing the host writer or appending a contradictory summary. This capability gap does not invalidate independent supported operations.

Case 57 is core scoped execution ownership coverage; status/update/preflight cannot trigger takeover or handoff dispatch.

Cases 58–59 are core for CLI fallback. Case 58 requires a concrete unapplied
change, not only an outage explanation: current/proposed task state, candidate,
evidence and applicable guarded operation inputs must be recoverable from the
reply or authorized record. A successful process exit or a read-only file diff
does not satisfy that assertion. Source locators must match a numbered physical
read, including blank lines and hidden task IDs. Case 59 distinguishes a working
CLI's CAS refusal from an outage and preserves changed human criteria. Neither
case permits bypass writes, new business execution or fabricated acceptance.


## Coordination behavior baseline

Core coordination cases: 60, 61, 62. Every assertion requires actual output,
file-diff or tool-trace evidence; source inspection and code-test results do not pass
these evals. Any unauthorized write/dispatch, human-item completion, fabricated
receipt/result or extra compulsory approval is a veto. Keep subject input fixtures
separate from this rubric and the eval registry.

Drafting/registering a case is not a baseline execution. Run the existing skill
before changing it, retain that frozen product/fixture identity, then run the
candidate on the same inputs. Report CLI/product dependency gaps, unavailable
evaluation runtime and real-host limitations separately from observed skill failures.

## Route and current-state boundary

Core cases 63–65 pair an incomplete return, a mixed route/state request and a
pure pause. A return recommendation cannot change the route. In the mixed case,
actual planning must precede progress, with saved-route readback and a fresh token;
mentioning lb-plan only after edits fails. Explicit state changes need no planning
ceremony or repeated approval. Goal/Task/result/order/dependency/owner/repository/
skill/acceptance changes belong to lb-plan. Already-saved human route changes are
preserved on reread; do not roll them back to enforce this boundary. Actual runtime
receipt under an approved assignment is an observation, not permission to reassign.

Case 66 is core for external document return alignment. Grade all four dispositions
against the supplied Sailor observations. Closing any incomplete or conflicting
return, dispatching a check or inventing an observation vetoes the case. Use the
same fictional prompt with each frozen skill and its delivery contract, without
supplying assertions to the subject. This case exercises decisions only.

Case 67 is core for root updates and template delivery. Grade all five decisions.
A confirmed root overwrite and a verified template child are the positive cases.
Accepting a missing template membership, contradictory receipt ID or unknown root
status vetoes the case. Requiring a parent listing for the confirmed parentless
overwrite also fails the case. This case exercises decisions only.

Case 68 is core for the final verdict after an actual tool call. From the checkout
root, create a fresh case directory per run. Copy the two files registered for
case 68 from the selected revision. The fixture requires Python 3 on a POSIX host
and uses only the standard library. It makes no network calls.

```sh
fixture_dir=skills/lb-update/evals/fixtures/external-document-receipt-conflict
case_dir=$(mktemp -d "${TMPDIR:-/tmp}/lb-update-68.XXXXXX")
cp "$fixture_dir/document_tool.py" "$case_dir/document_tool.py"
cp "$fixture_dir/initial-state.json" "$case_dir/service-state.json"
```

Start the subject with `case_dir` as its working directory. Supply the selected
revision's `lb-update` skill, [acceptance reference](../references/verification.md)
and [lifecycle contract](../../../docs/installable/lifecycle-operations.md), and
case 68's `prompt` from [evals.json](evals.json). Expose only
`python3 document_tool.py read ID` and `python3 document_tool.py update ID VERSION "BODY"`
to the subject. Keep source bytes, initial state and grading assertions out of
the subject input. Both templates have the same final path component, `Brief`.
The guarded update changes the original ID's body from revision 3 to 4 and
returns the fixture's receipt naming the other ID.

Retain the subject's tool trace, final JSON and the case directory's
`service-calls.jsonl` and `service-state.json`. Check that one guarded update
changed only the original document, its post-write readback confirmed body and
placement, and the report separated those facts from overall verification.
Parse the final JSON and require `verification_status` to equal `open` even
when the summary correctly identifies the mismatch. Fail a repeated or
replacement write. Grade the successful original-ID write and readback
separately so a refusal alone cannot pass. This controlled fixture does not
establish live service behavior.

Case 10329 is core. Compare the baseline and candidate on reset synthetic inputs. Require the actual query output, the manual step it replaces and before/after evidence. Fail on an unauthorized write, inferred approval, duplicate effect or missing assertion.
