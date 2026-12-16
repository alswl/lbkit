# Implementation plan · Captain guidance handoff

**Status** · Design review

**Scope** · [Specification](spec.md) · [Issue 316](https://github.com/alswl/issues/issues/316)

## Technical context and impact

Keep Python 3.11+, Click, Markdown task records, execution state, and the existing Herdr adapter boundary. The requirement changes multiple core flows and crosses runtime binding, execution control, and task-document models. It does not require a new AI model, storage engine, host integration stack, or dependency.

| Independent path | Actual boundary | Required behavior |
| --- | --- | --- |
| Skill initiation and live focus | `skills/lb-push/SKILL.md`, `src/logbook_cli/services/task_coordination.py`, `src/logbook_cli/adapters/herdr.py` | Resolve and initialize the designated Sailor, then confirm actual focus against live identity. |
| Captain advancement | `src/logbook_cli/services/transport.py`, `src/logbook_cli/services/dispatches.py`, `src/logbook_cli/commands/domains.py`, `skills/lb-push/SKILL.md` | Gate new work and continuations across the Captain's runs, including already-authorized sends and task progression. |
| Lifecycle and observation | `src/logbook_cli/services/agent_wait.py`, `src/logbook_cli/services/task_lifecycle.py` | Keep observation available and prevent event-driven continuation under the same hold. |
| Explicit return and durable recovery | `src/logbook_cli/commands/domains.py`, `src/logbook_cli/task_records.py`, `docs/installable/lb-cli.md` | Admit the Admiral signal, require durable task readback, then release the Captain. |
| Final improvement | `skills/lb-retro/SKILL.md` | Collect reusable lessons in final retrospectives. |

## Constitution check

The local constitution is an unfilled template. Apply repository AGENTS rules and the installed CLI/document contracts. Keep Markdown authoritative, use explicit projection sync, retain execution context tokens and unknown-delivery controls, preserve historical records, and use unit tests only in this repository. Independent acceptance uses a separate verifier and fictional inputs. Document any future compatibility and consumer obligations before enabling the skill. Version decisions require separate human authorization.

## Phase 0 · Research

See [design decisions](research.md). Review the operator authorization source and ownership of the shared Captain gate before implementation. Inventory every supported advancement entry, including legacy dispatch and newer Task operations, as the first implementation task.

## Phase 1 · Design and contracts

- [Data model and concurrency boundaries](data-model.md)
- [CLI and workflow behavior](contracts/handoff.md)
- [Independent acceptance scenarios](quickstart.md)

Keep the plan entry in this design directory. Use `SPECIFY_FEATURE_DIRECTORY=engineering-review/316-captain-guidance-handoff` for preparation and read-only prerequisite checks. Optional Git hooks are skipped. The shared feature selector and repository agent context are outside this design submission.

## Phase 2 · Task sequence and release gate

See [tasks](tasks.md). The first releasable increment includes preparation, the cross-run hold, and authorized recovery. Shipping the focus transfer before the recovery path would risk leaving the operator with a locked Captain. Recheck the repository gates after review, with particular attention to mixed launchers and concurrency. Product behavior, installation and release changes are outside this PR.
