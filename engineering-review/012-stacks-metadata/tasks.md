# Tasks for Stacks metadata

The maintainer's explicit release after design review opens the implementation phase.

## Phase 1 · Setup

- [ ] T001 Add the approved CommonMark parser dependency to `pyproject.toml` and update `uv.lock` with the official index.
- [ ] T002 Review the source and response shapes in `engineering-review/012-stacks-metadata/data-model.md` and `engineering-review/012-stacks-metadata/contracts/cli.md` as the implementation inputs.

## Phase 2 · Foundation

- [ ] T003 Implement catalog/card schema, Markdown link resolution, source snapshots, and identity validation in `src/logbook_cli/services/stacks.py`.
- [ ] T004 Implement component tests for duplicate IDs, paths, normalization and source diagnostics in `tests/test_stacks.py`.

## Phase 3 · US1 candidate search

Independent test is [F02 and F03](quickstart.md#first-batch).

- [ ] T005 [US1] Add score, readiness, keyword matching and structured filters to `src/logbook_cli/services/stacks.py` with branch tests in `tests/test_stacks.py`.
- [ ] T006 [US1] Add find and resources, shared output handling and Click registration in `src/logbook_cli/commands/stack.py` and `src/logbook_cli/cli.py`.

## Phase 4 · US2 verification and refresh

Independent test is [F04 and F05](quickstart.md#first-batch).

- [ ] T007 [US2] Implement index and marker renderers, check comparison, publication and recovery semantics in `src/logbook_cli/services/stack_build.py`.
- [ ] T008 [US2] Add unit cases for region preservation, failed replace and stale detection in `tests/test_stack_build.py`.
- [ ] T009 [US2] Register check and build and route read/write diagnostics through `src/logbook_cli/commands/stack.py`.

## Phase 5 · US3 evidence through the installed Skill

Independent test is [F06](quickstart.md#f06-scoring-matrix) and [S01–S03](quickstart.md#real-skill-evaluation).

- [ ] T010 [US3] Write `skills/lb-stack/SKILL.md` and `docs/installable/stacks.md` with evidence admission, updates, recovery and installed relative links.
- [ ] T011 [US3] Define fictional Skill cases and core assertions in `skills/lb-stack/evals/evals.json` and `skills/lb-stack/evals/rubric.md`.

## Phase 6 · Cross-cutting delivery

- [ ] T012 Update `docs/installable/lb-cli.md`, `docs/guide/install.md` and `docs/dev/development.md` for opt-in usage, installer discovery and durable consumer responsibilities.
- [ ] T013 Run the local CI commands listed in `.github/workflows/ci.yml`, then identify the exact candidate SHA for external acceptance.
- [ ] T014 Supply the candidate and `engineering-review/012-stacks-metadata/quickstart.md` to independent verification for installed CLI and real Skill acceptance. Resolve failures and re-pin changed candidates.

T003 depends on T001–T002. T004 exercises T003. T005 builds on T003–T004, then T006 exposes the service. T007 uses the Card projection from T005. T008 and T006 can proceed independently once their respective inputs exist. T009 integrates T006–T008. T010 and T011 can be authored alongside T007–T009 from fixed contracts, and require the complete installed CLI for behavioral verification. T012–T014 follow integration. The first reviewable increment is US1 and the first release includes all three stories.
