# Tasks · Captain guidance handoff

Implementation starts after design approval. The [plan](plan.md) describes the affected paths and [acceptance scenarios](quickstart.md) define external evidence.

## Phase 1 · Setup

- [X] T001 Inventory advancement entry points and disposition of existing in-flight effects in `src/logbook_cli/commands/domains.py`, `src/logbook_cli/services/transport.py`, and `src/logbook_cli/services/dispatches.py`.
- [X] T002 Confirm the stable Captain key, trusted Admiral signal and actual focus readback before coding against `contracts/handoff.md` and `src/logbook_cli/adapters/herdr.py`.

## Phase 2 · Foundation

- [X] T003 Define the holder key, persistent generation and transition rules from `data-model.md` in `src/logbook_cli/services/captain_handoff.py`, using the existing execution authority and guarded storage.
- [X] T004 Add unit coverage for generation, idempotency, persistence and admission ordering in `tests/test_captain_handoff.py`.

## Phase 3 · US1 · Prepare and transfer focus

- [X] T005 [US1] Bind initialization readback to the exact live Sailor and task through `src/logbook_cli/services/task_coordination.py`.
- [X] T006 [US1] Serialize the gate reservation with prior admission and implement foreground confirmation and ambiguous-effect reconciliation in `src/logbook_cli/services/captain_handoff.py` and `src/logbook_cli/adapters/herdr.py`.
- [X] T007 [US1] Wire inspect/start and the dedicated entry in `src/logbook_cli/commands/domains.py` and `skills/lb-guidance-handoff/SKILL.md`.

Independent check: The designated Sailor reads back initialization before observed foreground focus. Wrong or uncertain identity never yields success.

## Phase 4 · US2 · Hold all Captain advancement

- [X] T008 [US2] Gate all inventoried advancement routes, including authorized sends, in `src/logbook_cli/services/transport.py`, `src/logbook_cli/services/dispatches.py`, and `src/logbook_cli/services/task_lifecycle.py`.
- [X] T009 [US2] Keep passive observation available and prevent automatic advancement under the hold in `src/logbook_cli/services/agent_wait.py` and `skills/lb-push/SKILL.md`.
- [X] T010 [US2] Add unit coverage for cross-run scope, the other-Captain control, and non-release events in `tests/test_captain_handoff.py`.

Independent check: A held Captain cannot advance the designated or unrelated authorized task through any inventoried entry. Ordinary events leave the gate active.

## Phase 5 · US3 · Recover on Admiral return

- [X] T011 [US3] Bind explicit return authority and replay checks to the current generation in `src/logbook_cli/services/captain_handoff.py` and `src/logbook_cli/commands/domains.py`.
- [X] T012 [US3] Implement inquiry, durable Markdown recovery evidence, explicit sync and guarded readback before release through `skills/lb-guidance-handoff/SKILL.md`, `src/logbook_cli/task_records.py`, and `src/logbook_cli/services/captain_handoff.py`.
- [X] T013 [US3] Verify stale signal, incomplete inquiry, retry after failed sync, and single release in `tests/test_captain_handoff.py`.
- [X] T014 [P] [US3] Specify the final improvement and blocker-resolution review in `skills/lb-retro/SKILL.md`.

Independent check: A trusted return opens inquiry, and only matching task readback permits release. Permission checks remain effective after release.

## Phase 6 · Contracts and independent acceptance

- [X] T015 Document the installed CLI and coordination promises and any consumer compatibility obligations in `docs/installable/lb-cli.md`, `docs/installable/coordination.md`, and `docs/dev/development.md`.
- [ ] T016 Supply exact candidate, skill and launcher identities and request external baseline/candidate acceptance against `quickstart.md`. Keep integration and real-runtime artifacts in the independent verification environment.

Phases 1 and 2 establish identity and serialization. US1 and US2 share admission rules, then US3 completes the recovery lifecycle. T014 can proceed alongside recovery code once the recovery report fields are agreed. External acceptance requires all three story slices. Expose the feature only after the complete lifecycle is approved and verified.
