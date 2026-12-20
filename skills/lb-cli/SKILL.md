---
name: lb-cli
version: 0.6.1-dev
description: "Use the lb CLI to inspect or change logbooks, tasks, configuration and runtime bindings. Use for lb command selection, JSON inputs, version_token/CAS conflicts, human-confirmed task changes, Herdr resource creation or CLI failures. Collaboration planning and advancement remain with their owning lb skills."
---

## Select an existing operation

Run `lb log capabilities LOG --task-id TASK --json` to check layout, support,
sync requirements and token sources. Omit the ID for a layout check. Use
`--diagnostics --json` on Task reads and edits. Follow the ID after a move,
compare the preview with the saved location, and stop on ambiguous identity.
Refresh the affected context on a version conflict. Verify authority on refusal.
For unknown delivery reconcile the original operation without resending.

## New-run document and Task operations

Initialize an authorized new Logbook with `log init-state LOG --name NAME`;
explicitly identify short Task IDs, then `log sync-state LOG`. Document edits take
no caller token, save Markdown only, and return sync_required. Sync explicitly
after each authorized edit batch; status/context reads never sync. A failed sync
leaves the saved Markdown authoritative. Use current Markdown and actual evidence,
not a stale projection, when interpreting state.

Use Task assign/bind-execution/agent inspect/send with fresh execution context
and --expect-execution-version. Use agent monitoring context/configure for targets,
and event/answer/wait with their monitoring token. Configuration tokens remain
separate. For results use artifact → sync-state → result-source; for completion use
complete → sync-state. Sources reference the original same-Task binding or explicit
subject+basis. No new-run Dispatch/Attempt or record-result/accept flow applies.

The generic token guidance below applies to execution, monitoring, configuration
and older command surfaces; it does not require document CAS for new runs.

# Use the lb CLI

## Recover through the public document contract

After a document-save or sync error, inspect the command's actual outcome, reread
the current Markdown and use the published help/contract. A failed sync does not
undo an already saved artifact. Once the current document is valid, retry only the
unfinished local step; preserve original operation and provenance, without resend.

If this invocation encounters a save or sync failure, retain it in the next user
update and final reply even after recovery. State separately what was saved (or
not applied), why sync failed, whether it has recovered, and any remaining local
step. For example: "Artifact link saved; sync rejected a duplicate Task ID and
has now recovered; no work was resent." Report only failures observed in this
invocation; do not repeatedly surface unrelated historical errors.

Honor the host's source-access boundary. A consumer update does not implicitly
authorize inspecting or patching lbkit's implementation, even if a submodule makes
it visible. Do not use source lookup to guess undocumented state or recovery
semantics. If public context is insufficient, report the exact pending step and
contract gap and continue independent authorized work. Toolkit development or
source-level debugging requires its own applicable scope.

## Discover the installed candidate

Resolve the consuming repository root and read its AGENTS.md. Use the repository's
actual CLI: `./.lbkit/bin/lb` in a consumer, `./bin/lb` in the source checkout, or
an explicitly verified installed `lb`. Preserve the caller cwd and pass `--root`
explicitly when the target is elsewhere. Do not install dependencies or change
providers just to run a read command. Report an unavailable CLI and continue useful
authorized read-only work; never replace guarded writes with raw state edits.

Read `--version`, `--help` and the selected command's `--help` from that same
candidate before assembling unfamiliar flags. Consult the [CLI contract](../../docs/installable/lb-cli.md)
and [domain commands](../../docs/installable/domain-commands.md) for schemas.
Do not use retired aliases or infer a command from an old session.

## Choose the object and operation

| Intent | Command family / source of truth |
| --- | --- |
| Read project tasks/state | `log context/check/state`, `task list/show`; context supplies document version_token |
| Change identified Task state | `task start/complete/pause/resume/block/unblock/cancel/reopen`; use its stable task ID |
| Change an unidentified checkbox | `task update --stage ... --task ... --status ...`; use exact current text |
| Change configuration | `config show/check/resolve/update`, `config agent/recipe ...`; read the configuration token |
| Inspect definitions and usage | `skill list/show/check/history`; availability is distinct from runtime readiness |
| Bind/send/observe a session | `agent bind/inspect/send`, `agent observation/event/answer/wait`; consult the operation-specific token/identity contract |
| Create Herdr resources | `herdr -- NATIVE_ARGV...`, `agent herdr open/close-session`; see below |

The CLI performs bounded operations; Skills own planning, delegation, interpretation
and acceptance. A status question remains read-only. Do not launch agents or write
progress simply because a next task is available. A transport receipt is not Sailor
acceptance or Task completion.

## Guard each write

1. Read fresh context for the exact target. Unified Run document edits omit
   the caller token and require explicit `log sync-state`. Legacy document edits
   use `--expect-version TOKEN`. Configuration, execution and Observation
   tokens come from their own context commands.
2. Read exact inputs and the relevant contract; JSON files must resolve inside root.
   Use stable IDs for identified tasks. Never bypass identified lifecycle with update.
3. Use `--dry-run --json` when supported to inspect the candidate; preview grants
   no new authorization. A successful preview does not reserve a token.
4. Execute the authorized change, supplying a current token where required. Inspect output
   and resulting state; do not translate command success into business acceptance.
5. On CAS refusal reread and reassess the pending change. Never retry blindly or
   substitute a token from a different file. On uncertain runtime delivery inspect
   or reconcile the original operation; rereading a token does not authorize resend.

For human-owned task state changes, obtain explicit human confirmation first and
pass `--confirmed` on the task state command. Pending-to-active remains permitted
without it. For example, after the human confirms completion:

```sh
lb log context log.md --json
lb task complete log.md TASK_ID --basis 'Human confirmed completion' --confirmed --dry-run --json
```

Apply with the same authorized inputs without dry-run. Add the fresh Logbook
token for legacy writes, or run `lb log sync-state log.md` after unified edits.
`--confirmed` expresses the caller's already-received human confirmation; it cannot
manufacture consent, clear a preflight gate, bypass CAS/dependencies/state checks,
or authorize changes beyond the specific human instruction. Include the
confirmation basis in semantic commands. An unconfirmed human completion remains refused.

For separately approved human content, use `task note --confirmed` to add a
source/criterion or replace its exact same-kind annotation with `--replace-line`;
use `task artifact --confirmed` for the approved result. Use
`task rewrite --confirmed --decision SOURCE` for approved wording on an unfinished
human task. Rewrite preserves task ID, human ownership, repositories, checkbox,
position and children. Reopen a completed task through the authorized lifecycle
before changing its result criteria; confirmation does not waive this requirement.
Unconfirmed human details retain the additive Status exception only.

## Keep Herdr implementation boundaries

Sailor delegation selects a collaboration adapter; Herdr is its current concrete
implementation. Read the [Herdr guidance](../lb-push/references/herdr.md).
Use `lb --root ROOT herdr -- tab create ... --no-focus` or the corresponding pane
operation, with explicit host workspace/cwd/target and approved wrapper. The
prefix belongs to visible tab/pane names; never put it on the logical Agent ID.
`agent herdr open` is a native-runtime pane fallback, not a replacement for an
approved wrapper. Generic `agent open/close-session` no longer exist.

For a configured execution-seat policy, inspect `lb agent herdr capacity --json`
and use supported managed creation syntax. Exit 4 refuses allocation when
capacity cannot be enforced. With the policy omitted, unsupported creation
retains native forwarding with `configuration_not_applied`. Unknown commands
pass through. An arithmetic remainder grants no parallel dispatch permission.
On uncertain allocation, retain the operation ID and follow the
[capacity reconciliation contract](../../docs/installable/lb-cli.md#herdr-execution-seat-capacity)
before retrying. On partial naming failure retain known IDs. Never blindly
allocate again, delete resources or rename an unrelated resource.

For an identified Task's current execution binding, use `lb task agent inspect`
and `lb task agent send` with the Task and binding ID. Only send takes
`--expect-execution-version`. Use `lb agent inspect` and `lb agent send` for a
legacy Dispatch. Preserve the existing guarded send requirements during recovery.
`config check` and `resolve` prove no runtime adoption.

## Report precisely

State the command/result and actual scope, with fresh file locators when useful.
Separate a proposed change, a preview, an applied write, runtime transport,
acceptance and publication. Name unsupported or NOT_RUN checks; keep human/Git and
consumer-upgrade permissions unchanged. See the [configuration contract](../../docs/installable/configuration.md)
and [document state contract](../../docs/installable/document-state.md) for details.
