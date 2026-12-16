# Design decisions

## Captain-wide state

**Decision.** Key the hold by the stable native Captain session and Herdr server within the local operator profile. All repositories in the profile use the same gate. Serialize admission per Captain and fence pending unattributed work before starting a hold.

**Rationale.** Task-local or pane-local state misses unrelated work and permits a manual focus switch or process restart to bypass the hold. A skill instruction alone cannot fence CLI paths.

**Alternatives.** A task-level pause fits a single assignment. An in-memory flag disappears on restart. Neither satisfies the cross-run invariant.

## Focus and recovery ordering

**Decision.** Persist the gate before requesting focus. Distinguish pending focus from confirmed focus. Treat uncertain focus as a held operation and reconcile readback before retry. After the Admiral signal, commit and verify the task report before releasing.

**Rationale.** Shell exit status and focus are separate observations. The ordering favors a recoverable pause over a window where another task can advance. Durable report evidence allows safe retry after interruption between report publication and release.

**Alternatives.** A single unlock command would admit advancement before the audit record exists. Polling focus or using completion as a release signal does not establish Admiral authority.

## Review decisions

Confirm the trusted Admiral signal source under the runtime's operator identity model. Confirm where a stable Captain identity and its shared write lock can be acquired across supported work directories and launchers. Review native focus readback capability in the authorized adapter before exposing the flow. Unsupported or unverified capabilities must fail closed. The exact CLI naming in the contract is proposed for review.
