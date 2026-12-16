# Data model

| Record | Identity and fields | Validation |
| --- | --- | --- |
| Captain gate | Native Captain session and Herdr server scope in a local operator authority, active handoff ID, generation and phase | One current handoff per Captain. Run, workspace focus and pane names are evidence only. |
| Handoff | Unique ID, originating task/run, verified Sailor binding and session identity, initialization receipt, focus operation and evidence | Bind operation to identity and current context. Preserve the operation on ambiguous delivery. |
| Return signal | Handoff ID, Captain ID, operation ID, trusted operator evidence and gate generation | Admiral authority comes from the trusted invocation path. An asserted role string or message is insufficient. Reject stale or replayed signals for a different generation. |
| Recovery report | Handoff ID, guidance, actions taken, decisions, remaining work, and source references | Markdown on the bound task is authoritative. Require all four categories and distinguish confirmed absence from unresolved evidence. Record explicit sync and verify matching readback. |

## Transitions

1. Verify the designated binding and confirm initialization readback. Reserve the Captain and persist the focus operation before the external effect.
2. Enter `focus_pending`. A confirmed foreground target for the same live binding moves the gate to `held`. An ambiguous result retains the gate and operation identity for reconciliation.
3. A valid explicit return moves `held` or unresolved `focus_pending` to `recovering`. Reconcile any ambiguous focus operation before finalizing recovery.
4. After the Captain's inquiry, publish the Markdown report, synchronize the projection and verify readback. Only then atomically transition the matching generation to `released`. Retain the completed handoff for audit and retries.

Serialize admission of advancing effects and handoff start against the same profile-wide Captain key, independent of Git roots. A separate registry lock serializes state publication. Before issuing focus, reject preparation while a previously admitted advancing effect could still execute or is unresolved. Reject fresh advancing effects while the gate is active even if older Task or Dispatch authorization remains current. Revalidate authority and context at each effect boundary. Retry the same operation idempotently. A stale generation cannot release a later handoff. A failed report write or sync keeps the gate active. If a crash follows report publication, read back the current bound record, verify its content and resume the existing recovery without adding a duplicate.
