# Feature specification for Stacks metadata

## User scenarios and testing

### US1 · Find a candidate and its resources (P1)

A consumer searches its repository's cards by terminology or alias, narrows results by structured filters, and retrieves the resources for a selected card. A consumer integrating a workflow makes its own query and decides what to adopt.

**Independent test.** Install lbkit into a fictional repository with two cards sharing a tag. Search for a card alias, combine provider, tag, resource kind and readiness, then retrieve the selected card's resources by ID. Repeat before and after a build and compare query results.

### US2 · Check and refresh the catalog (P1)

A maintainer validates source and generated files, then explicitly builds their catalog. A second build preserves every byte. After a discontinued build, a maintainer can safely rerun it to converge.

**Independent test.** Start with valid cards and a README with manual text. Check stale state, build, verify the two targets and manual text, and build again. Repeat with an invalid link and verify that build changes no target.

### US3 · Maintain evidence through the installed Skill (P2)

An authorized operator records a trial for a card and main Logbook, then updates that same record after a successful verification. A reader can see both evidence coverage and readiness. A consumer can relocate a Logbook while retaining evidence identity.

**Independent test.** Use a supported model runtime and the installed Skill. Record a trial, replay it, then verify it. Read back one evidence record, a refreshed catalog and the observed score. Repeat with write authorization withheld and check that the repository bytes stay unchanged.

## Requirements

- **FR-01** A repository opts in through `stacks/`. The installed CLI offers find, resources, check and explicit build, with text and JSON domain results.
- **FR-02** Query results have deterministic matching, filtering and order. They expose card identity, repository paths, resources, adoption conditions, evidence counts, maturity and readiness.
- **FR-03** Consumers own card Markdown, the catalog and evidence. Querying and checking read current source without writing or reaching a network service.
- **FR-04** Diagnostics distinguish disabled, empty, no match, invalid, stale and interrupted or conflicting writes. Source errors prevent all build writes.
- **FR-05** Build owns an index and a bounded README region. It preserves hand-written bytes, skips unchanged files and supports convergence after partial publication.
- **FR-06** A card has one current evidence record per main Logbook. Retrying or verifying replaces that record. Logbook relocation preserves identity.
- **FR-07** Maturity covers scores zero through five. Readiness requires all four conditions of adoption, lightweight operation, event-driven operation and at least one successful verification.
- **FR-08** The official installed Skill queries locally and performs authorized evidence edits with build and check. CLI writes of source evidence are deferred.
- **FR-09** Workflows are independent. Consumer-created callers can use generic queries. Workflow mappings, default recommendations, legacy compatibility and data migration are outside scope.

## Key entities

A catalog registers main Logbooks and resolves their stable IDs. A card describes one stack, its adoption attributes and resources. A use records the current outcome for one card and Logbook pair. An index and README region project current sources.

## Success criteria

- **SC-01** Every fixed query returns the same ordered results from the same sources, including when generated files are stale.
- **SC-02** An identical second build changes zero bytes and reports zero updated files. A build blocked by invalid source changes zero output files.
- **SC-03** Independent fixtures observe all six maturity scores and all four readiness predicates independently.
- **SC-04** Installed Skill trials demonstrate one record across retry and verification, and zero writes when authorization is withheld.

## Assumptions

Consumers explicitly register each relevant main Logbook. A main Logbook may belong to a project, but Stacks requires only the consumer's registration and its local Markdown. Each consumer chooses its adoption policy. Stacks reports facts and never selects a default recommendation.
