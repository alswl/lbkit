# Implementation tasks for review

Implementation is authorized under the revised create-once rule. Dependencies follow phase order. T013 is the first integration gate after approval and precedes broader work. US3 follows that gate and the foundational phase. The independent external A1–A10 campaigns remain separate from product unit tests, targeted CLI acceptance and skill evaluation.

## First real integration slice

- [x] T013 Prove the host adapter boundary on one verified Prompt before broader implementation. Exercise operation-wide capability preflight, exclusive create on absence, successful complete initial publication, a competing native creator, post-index ownership of both roles and owner-private recovery cleanup on isolated real-host samples. Record unsupported operations as preview-only. Preserve existing placeholders and human edits.

## Foundation

- [x] T001 Define pair resolution, logical identity and parent front matter, trusted transitive resolution and reverse impact across legacy aliases and declared children in src/logbook_cli/services/workflows.py. Cover unique, shared, missing, duplicate and escaping paths in tests/.
- [x] T002 Define guarded preview manifests and per-step recovery decisions in src/logbook_cli/services/workflows.py and src/logbook_cli/storage.py. Specify owner-only durable pre-effect snapshots, minimum recovery bytes, retention cleanup, original receipt and digest retention. Unit-test changed inputs, changed chain membership, equal-byte retargeting, late descendants, identity substitution and lost acknowledgements.

## US1 · Maintain and inspect

- [x] T003 [US1] Extend show/check/render/update in src/logbook_cli/commands/workflows.py and its service. Preserve docs-only token behavior and lifecycle restrictions. Show effective structure and child prompt with logical and physical origins. Guard the old and proposed reverse closure under publication. Audit workflow create/update/set-status, generic path writers and metadata writes for shared bypass. Preserve authorized unshared prompt and legacy unshared docs paths. Test stage/slot and component selection.
- [x] T004 [US1] Connect static validation to existing skills, dependency and gate readers under src/logbook_cli/services/. Unit-test absent, ambiguous, cyclic and pending cases with source locators.
- [x] T005 [US1] Align skills/lb-workflow/SKILL.md and docs/installable/lb-cli.md on pair ownership, optional legacy Thinking, diagnostics and shared-target previews.

## US2 · Start or continue

- [x] T006 [US2] Extend the workflow-backed log create path and add reviewed prompt initialization in src/logbook_cli/commands/ and services/workflows.py under src/logbook_cli/. Use verified source membership for alias and declared-parent creation. Emit a separate logical selection record. Preserve original provenance shape and exclusive main creation.
- [x] T007 [US2] Specify adapter create-only and post-publication readback capabilities in skills/lb-update/references/document-adapters.md. Implement the capability check and pending-operation transitions at the workflow service boundary. Unit-test resume precedence, human-edit divergence and operation identity.
- [x] T008 [US2] Update skills/lb-scaffold/SKILL.md and docs/installable/lifecycle-operations.md for pre-create preservation, post-create receipt and binding verification, exclusive initial publication and recovery. Verify the separate selection in Thinking, surface chain and prompt drift alongside the original docs pin on diff, and handle absent historical selection. Retain explicit sync, legacy diff and reference-only exit.

## US3 · Migrate a template

- [x] T009 [US3] Add migration inventory and read-only proposed dispositions in src/logbook_cli/commands/workflows.py and its service. Preview symlink-entry conversion to a regular child declaration while preserving the shared target. Unit-test duplicate sources, absent destinations, no-op and interrupted steps.
- [x] T010 [US3] Document explicit adoption and compatibility in docs/dev/development.md and docs/installable/lb-cli.md. Document old pins, optional files and the inability of older binaries to enforce shared protections. Require guarded-build verification or host exclusion for write-capable clients. Leave version selection to the owner.

## External verification

- [ ] T011 Execute A1–A10 through the installed CLI in the external verification repository using quickstart.md. Capture actual file effects and failure injection.
- [ ] T012 Independently execute A1–A10 using installed skills in reset external consumers. Grade observed decisions and protected writes, record unavailable coverage and compare with CLI evidence.
