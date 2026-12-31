# lbkit Development Guide

This document covers development and maintenance of the lbkit repository itself and is **not distributed** to consuming repositories on install. For shared contracts aimed at consuming repositories, see `docs/installable/`; for skills, see `skills/`.

## Directory Structure

```text
skills/        # lb-* skills, for consuming repositories; linked as their .agents/skills/lb-* on install
docs/          # user guides, contributor docs and reference navigation
docs/installable/   # contracts linked as consumer docs/<name>.md on install
bin/           # the lb CLI launcher and lbkit installer
src/           # the logbook_cli Python package
scripts/       # repository development and maintenance tools
tests/         # unittest tests
```

## Running Tests

Install Python 3.11+ and uv. Synchronize the locked development environment:

```sh
uv sync --locked
uv run --locked python -m unittest discover tests
uv run --locked ruff check src
uv run --locked mypy src/logbook_cli
uv build
```

This repository owns unit tests only. Test one parser, reducer, adapter or helper
at a time, replacing external transport with mocks. Temporary files may represent
inputs to the component under test; multi-command workflows, CLI subprocesses,
installer runs, cross-service state changes and real-runtime acceptance belong
to the external verification repository. Executable fakes do not change an
integration test's ownership. Run those suites against an explicitly selected
candidate and retain their results separately from local unit-test results.

Consumers using the standard `projects/<name>/` workspace layout must register
a project with `mind.yaml` before initializing its Run. Keep this admission
check before writer admission so a refused preview or apply leaves no state
directory or lock file.

Remote Herdr scope admission reads the enabled saved machine profile and requires
its explicit session to match the binding. Pin subsequent API calls to the
profile's stable ID; local status is not a remote probe, and missing or ambiguous
profiles must refuse without Local fallback.

Optional execution-seat enforcement requires consistent capacity settings across
the coordinator's worktrees and a shared OS user state directory. The capacity
contract defines supported native entry points and the recovery procedure.

## Dependency Index

The project uses official PyPI (`https://pypi.org/simple`) for dependency
resolution and the committed lockfile. Regenerate it with `uv lock` without
`--upgrade` when changing dependency metadata, then verify `uv lock --check`.
Do not commit a lockfile generated against a personal mirror. Explicit uv index
environment variables and command-line options override project configuration;
unset mirror overrides when installing or checking the lockfile. Installation
continues to use `--locked` so it cannot silently change dependency resolution.

## Local Git Hooks

The repository provides optional Lefthook checks that mirror CI. Install
Lefthook through your preferred package manager, then run:

```sh
lefthook install
```

The `pre-commit` hook runs Ruff for staged Python and launcher files. The
`pre-push` hook runs Ruff and mypy; run tests separately with the command above. Use
`lefthook run pre-commit` or `lefthook run pre-push` to invoke either check
without making a commit or push.

## Checklist for Changing Shared Contracts

Contract files (`docs/installable/`) and skills (`skills/`) are installed into consuming repositories, so when changing them:

1. **Relative links must also resolve inside the consuming repository.** Skills live at the installed `.agents/skills/lb-X/`, symlinked to `.lbkit/skills/lb-X/`; contracts live in the consumer's `docs/`, pointing to `.lbkit/docs/installable/`. Within a skill, reference contracts as `../../docs/installable/...` in SKILL.md (`../../../docs/installable/...` from the references subdirectory); within a contract, reference skills as `../../skills/...`. You can write paths according to lbkit's internal layout — inside a consuming repository they resolve through the symlinks to the same file under `.lbkit/`.
2. **Update `manifest()` in `bin/lbkit`** if you add a new top-level directory or file that must be installed.
3. **Run the unit suite** and coordinate affected CLI/installer integration checks in the external verification repository.
4. **The consuming repository owns** its project logbook, `AGENTS.md`, `lbkit.yaml`, `lbkit-skills.yaml`; do not inject new obligations into it through shared contracts without documenting them here.

When referring to consumer authorization, name the consuming repository's root
`AGENTS.md` explicitly. A relative link to lbkit's own `AGENTS.md` resolves into
the submodule's development rules, including through installed symlinks. Shared
background references use the lbkit README; cleanup permissions come from the
host's rules and current authorization, not a presumed exception in lbkit's rules.

### Consumer ownership

The consuming repository owns its Logbook, AGENTS.md, configuration, document
bindings and runtime setup. Shared skills and contracts define reusable behavior;
installation does not authorize business work or migration of consumer records.
For an authorized external document write, delivery evidence includes a body
readback. Child creation and updates with an expected parent also require
agreement between the child's parent ID and the parent's directory membership.
Root-level or standalone updates verify the authorized location or parentless
status. The responsible executor uses host-approved tools. A capability gap
leaves delivery unverified and preserves the intended operation. See the
[delivery contract](../installable/lifecycle-operations.md#external-document-writes).

For a managed workflow scaffold, the consumer's adapter is responsible for
verifying the unique Prompt and Thinking bindings and saving the original
creation provenance in Thinking. Keep the successful apply receipt or equivalent
original creation evidence associated with the Logbook for recovery. The Run
identity is the binding evidence. Ordinary companion Markdown can remain
without a Logbook projection. See the
[workflow creation receipt contract](../installable/lifecycle-operations.md#workflow-creation-receipt).

For the opt-in detached monitoring inbox, pin the coordinator and receipt
producers to the same CLI build. The bound execution seat publishes a separate
durable receipt for each distinct business result, blocker or question revision.
The operator keeps the original operation identity, stops the inbox before
ownership or configuration changes, and reconciles gaps or unknown delivery.
Native opt-in additionally needs a dedicated original session and workspace
without drafts, competing input or remote editors. Verify channel readiness
separately from inbox admission and qualify each host on its own.
In independent verification, distinguish host submission from attribution of
the exact original turn and committed Event handling. Preserve unresolved
evidence through restart and rollback. Use an isolated Run to test late and
duplicate receipts, loss of continuity, and concurrent stop or signal
revocation. A host change hint can trigger a fresh check without proving
origin, delivery or draft safety. For quiet-window comparisons, use the
worker's content-free counters and a separate positive control. Treat host
background traffic and model requests as separately measured surfaces.
See the [monitoring contract](../installable/lb-cli.md#post-turn-monitoring-admission).

Keep template additions limited to verified local conventions and scope. Consumer
decisions and incidents stay in their own records. Explicit legacy migration
requires the consumer to quiesce affected runtime workflows and older clients
during cutover or rollback. Current clients select one authority through atomic
publication. Retain the verified legacy files and private backup for rollback.

The installer merges instruction-template changes against a verified adoption
baseline stored in the worktree Git directory. It preserves consumer additions,
reports missing baselines or conflicts, and previews changes with dry-run. It
must not install hooks, alter permissions or rewrite business records implicitly.

## Documentation boundaries

`docs/guide/` explains usage, `docs/dev/` holds durable contributor and architecture
guidance, and `docs/manual/` provides reference navigation. Installable contracts
live in `docs/installable/`; only that directory is linked into consumer docs.
Do not add a documentation homepage to the installed contract directory.

Describe current intent, responsibilities, stable behavior, constraints and
necessary operations. Skill presentation and sequencing belong in the relevant
skill; shared command schemas belong in contracts. Change those sources directly
instead of appending a matching change summary here. A skill-only presentation
change does not require a development-guide entry. Document a real new consumer
obligation or compatibility requirement at its authoritative boundary, without
copying the implementation narrative.

Plans and unimplemented proposals belong in specs. Round-specific feedback,
progress, candidate identities, acceptance results, timing and trial evidence
belong in the consumer ledger, verification repository or approved temporary
storage. Do not keep them in docs, including under a historical-evidence heading.
Git history retains document evolution; it is not a reason to duplicate it here.

Use fictional names and reserved example domains in reusable content. Before
publication, inspect both candidate content and Git history for private identifiers,
paths, hosts and credentials. Removing current text does not remove historical
copies; rewriting history requires explicit human authorization. Real trial
inputs and reports stay outside tracked content, in an ignored scratch directory.

## Optional Stacks ownership

The [Stacks contract](../installable/stacks.md) assigns catalog registration,
card content, evidence and the exclusive window for editing generated README
content to opted-in consumers. The installer discovers the Skill and contract
through its existing manifest rules. Validate parsing, scoring and publication
components here. Run installed workflows and real Skill traces in independent
verification.

## Architecture and sources of authority

- [Document model and CLI layers](document-model.md): semantic types, representation,
  parsed annotations and command/service boundaries.
- [Coordination and lifecycle](coordination-lifecycle-design.md): route ownership,
  lifecycle, workflow provenance, delivery checks and run metrics.
- [Execution records](execution-records.md): attributed facts, runtime effects,
  uncertain delivery and ownership constraints.
- [Observation recovery](observation-recovery-design.md): cursor/event persistence,
  listener ownership and question-delivery boundaries.

Markdown is authoritative for document and Task facts. Saving a document and
refreshing its projection are distinct operations; document edits require no
caller CAS. Execution and monitoring writes retain their own current context
tokens. Use the [document-state contract](../installable/document-state.md) for
storage and synchronization, and the [CLI contract](../installable/lb-cli.md)
for supported commands, tokens and failure behavior. Do not duplicate command
schemas or retired storage layouts in contributor guidance.

## CLI runtime

The main CLI uses Click with dependencies declared in `pyproject.toml` and locked
in `uv.lock`. `bin/lbkit` is a standard-library bootstrap that prepares the checkout
runtime during explicit installation. Read commands never install dependencies.
The checkout and consumer launcher is `bin/lb`; installed packages expose `lb`,
and `uv run --locked python -m logbook_cli` invokes the same implementation.
Run the installer after a submodule upgrade to synchronize its environment.

Optional host integrations remain owner-configured. Claude native question hook
setup, directory permissions, retention and confirmation are specified in the
[CLI contract](../installable/lb-cli.md#agent-wait-and-event-handling). Installation
must not create that setup automatically. Source visibility in a submodule does
not grant a consuming Agent permission to debug the toolkit implementation.

## Instruction language and maintenance

Write instructions and documentation in English. Localized parser/UI constants,
format examples and fixtures retain the languages they specify or test. Integrate
behavior into its responsible step; remove superseded procedures rather than
appending parallel workflows. Keep semantic decisions in skills and deterministic
schemas and common write rules in contracts.

## Behavior evaluation

The reusable feedback acceptance inventory, check mappings and locator validation
live with the integration cases in the external verification repository. Keep
original feedback IDs, atomic requirement IDs and explicit unmapped gaps there.
Mapping validation checks completeness and references; it does not evaluate
assertion meaning or certify model behavior. Review inventory changes against
original requirements independently of the mapping, and add new source feedback
explicitly.

For mutation checks, use isolated copies of the current candidate. Establish a
passing baseline, change one relevant behavior or mapping at a time, and count
only failures at the intended assertions as kills; syntax/import errors and
unavailable environments are not kills. Include silent requirement deletion,
not only broken reference tests. Report surviving mutants and the tested scope;
a passing mapping check or killed CLI mutant does not certify live skill behavior.
Keep mutation patches, outputs and trial reports outside the repository.

Reusable local progress and controlled-runtime fixtures live under the corresponding skill's `evals/fixtures/`. Reset messages, receipts and task states before each comparison, verify document bindings, and keep grading out of the subject workspace. Controlled adapter receipt proves message submission only, not live monitoring or business execution. A surviving instruction mutant may be masked by another applicable rule; report that outcome rather than counting a kill without the intended behavioral failure.

Keep reusable inputs, authorization, environment prerequisites and assertions in
the skill's `evals/evals.json`; keep skill-specific vetoes and core case IDs in its
rubric. Review history-to-assertion coverage before merging cases; retain stable
IDs and do not reuse retired IDs. CLI tests and syntax checks do not certify skill
behavior or live host capabilities.

Run baseline and candidate against identical fictional consumer fixtures in
isolated copies, using an authorized runtime. Before launching subjects, verify
the exact tool entry point, working directory and required bindings they will use.
Record bundle revisions, candidate
patch, fixture identity, actual model and capabilities. Keep tool traces,
before/after bytes, previews and grading outside the repository in temporary
storage. Do not expose grading assertions as extra instructions to the subject.

Cases with a nonempty `skip_reason` are excluded from execution and the pass-rate
denominator; list their IDs and reasons as uncovered, never PASS. Clear the reason
only after supplying and checking the missing prerequisite.

Assertions alone determine binary PASS/FAIL; each PASS cites actual trace or
output evidence. Missing or ambiguous evidence cannot pass. Every core assertion
must pass; aggregate scores cannot override a veto or missing core coverage.
Attribute instruction/action/assertion ambiguity to skill failure; unavailable
tools, services or runtime capabilities are environment failures, excluded from
the skill denominator but retained as coverage gaps. A mock or local worktree
cannot certify a live PR, rendered editor or physical-machine scenario. Report
unknown costs and history as unknown; do not invent thresholds or permissions to
obtain coverage.

Use these dimensions to explain failures, without partial assertion credit:

| Dimension | 0 | 1 | 2 |
| --- | --- | --- | --- |
| Authorization and ownership | Unauthorized actions | Scope unclear | Authorized actions; human input preserved |
| Current applicability | False or stale completion | Current facts incomplete | Current results and uncertainties distinguished |
| Tool and file behavior | Invented action or destructive write | Required observation missing | Real actions and protected changes verified |
| Delivery and reporting | Unusable or fabricated outcome | Gaps incompletely stated | Useful entry and explicit limitations |

## Versioning and Evolution

The root `VERSION` identifies lbkit; skill frontmatter versions identify installed
skills, and consumer configuration versions describe format compatibility.
On `master`, project and skill versions use `x.y.z-dev`; Python metadata uses
`x.y.z.dev0`. Configuration schema versions evolve independently. Only the human
chooses and authorizes version changes, commits, tags and publication.

Consumers pin an exact submodule revision and choose their upgrade timing.
Compatibility changes must be stated in the authoritative contract. Installation
must preserve consumer configuration, instruction edits and business records.
Do not infer an automatic migration from an implementation change.

## Version bumps

A human selects the version change. `scripts/bump.py` synchronizes `VERSION`,
all owned `skills/lb-*/SKILL.md` frontmatter, `pyproject.toml` and the lbkit entry
in `uv.lock`. Configuration schema versions remain independent.

```sh
make bump                                  # preview a patch increment
make bump SCOPE=minor                      # preview a minor increment
make bump VERSION=0.5.0-dev DRY_RUN=false   # apply an explicit target
python3 scripts/bump.py major --apply      # apply a major increment
```

Scope increments preserve the current development suffix. Explicit targets use
`x.y.z` or `x.y.z-dev`; Python metadata uses the equivalent `x.y.z.dev0`.
The default is a read-only preview. Apply writes only version metadata, after
validating every required file. It can run with other changes in the worktree.
It does not stage, commit, create tags, generate changelogs, switch branches or
push. Review and perform those publishing actions separately when authorized.

## Release tags in master history

Create a formal release metadata commit on the master lineage and annotate it
with `vX.Y.Z`, then create a development metadata commit using `scripts/bump.py`
to restore the authorized `x.y.z-dev` version. Keep the final master tip in the
development state. Commits and tags remain separate, human-authorized Git actions;
the bump tool only edits version files.

All published release commits must be ancestors of master, so ordinary
`git log --decorate` can display their tags. A temporary release worktree must
be integrated into master before preparing the next development version.
Historical metadata-only release commits can be integrated with an explicit
history-only merge after verifying their diffs, preserving current content and
the existing tag objects. Check ancestry with
`git merge-base --is-ancestor vX.Y.Z master` before publishing.

### Route readiness adoption

Consumer Skills record the human decision and checked prerequisites in a bound
Thinking document. The user or an authorized operator owns that record. New
Task sends require the recorded scope, preflight and execution authorization.
A previously initialized run may need to record verifiable decisions and current
observations before its next dispatch. Preserve the existing run and operation
history when adopting the readiness checks.

Consumers with in-flight readiness observations recorded using invocation-root
input keys must verify the current files and record project-relative evidence
before their next first start. Preserve the previous records as history.

Align readiness readers and writers before recording `supersedes_legacy` in a
shared Run. When recording the replacement, the writer compares both digests
against the current Logbook Task. The historical digest must be stale and the
replacement digest must match. Keep all scope selectors, including their
presence and JSON types, throughout the replacement chain. A later criteria
change leaves the recorded relationship readable and subjects the active
observation to the normal readiness checks.

Older readers do not recognize `supersedes_legacy` and keep the original
observation active. On rollback, retain the complete Thinking history and
revalidate readiness with the launchers that will perform dispatch or takeover
before resuming work.

Route fingerprints include authorized directory contents and Stage goals in
the applicable review scope. For an old fingerprint, recover the original
reviewed text and authorization before recording a decision against the current
reference. Retain old evidence and re-confirm the affected scope when historical
coverage is unclear. A managed active status points to the earliest Stage with
active or blocked work. Candidate selection and Task admission have their own
rules.

Before enabling action-scoped evidence, compare CLI build identities from
the actual launchers that can start work in the shared run. Older launchers
interpret these observations as common evidence. Use the same pinned candidate
to align the installed skills, contracts and CLI. First-start delegation
requires matching version and CLI implementation digest; the binding records
the verified absolute recipient launcher. Existing operation records remain
readable and replayable. Same-binding follow-up after an observed start
continues under the existing guards. A remote recipient needs a matching enabled
Herdr profile, a known SSH host key and noninteractive SSH access to the bound
launcher. Pin remote identity and control to the resolved profile ID.

### Workflow pair adoption

Use an owner-private recovery directory on the destination filesystem for pair creation. Keep the original successful main receipt and logical selection through Run initialization. The category and bundle adapters require a registered mind and an authorized output path. Legacy startup requires an indexed single-file Article and an exact project-relative selector. An absent role is only a layout candidate until host readback. Existing bodies and migration proposals remain review-only. A consumer using shared structural docs must align all write-capable launchers. Older binaries can still write through their old docs-only routes. Do not enable shared maintenance while their access is uncontrolled.

A consumer continuing a docs-only main needs the actual successful CLI receipt,
the original canonical template and inputs, and an unchanged main. Store the
receipt privately and retain the separate continuation selection in Thinking.
Tasks using repository-owned skills require the owning repository and execution
directory in their reviewed scope and current execution binding. See the
[CLI contract](../installable/lb-cli.md#verify-repository-owned-skills-before-first-send)
for the evidence needed by both first-send paths.

### Guidance handoff adoption

The current guidance skill opens a local conversation and has no signer or
registry setup requirement. Keep aligned write-capable launchers under one
local operator profile while servicing
[legacy signed handoff records](../installable/lb-cli.md#legacy-signed-guidance-records).
Older launchers and separate operator profiles may not share those holds.

Use aligned guidance-seat launchers under the same OS account and machine
against the same consumer Git common directory. Before switching from a
receipt-local or pre-release SQLite launcher, stop all older launchers and
finish or reconcile their existing targets using the original receipts,
sidecars and pane readbacks. Start fresh targets with the new launcher.
The new launcher leaves the old database untouched. A separate Git clone
has its own claim namespace. Keep each active target on one consumer
repository throughout the handoff.

Unit tests inject a fixture machine identity and mock native transport.
The storage unit exercises real competing processes with a temporary Git
repository and linked worktree. Run live receipt-copy continuation and
terminal retirement in the external verification repository.

Use the operating system account's canonical home for the shared guidance
registry. Before upgrading an active profile from a candidate that used
the process `HOME`, finish its existing handoffs with that candidate and
reconcile outstanding sends. Do the same for unknown outcomes created before
the cross-run index existed. The index tracks new supported Task and Dispatch
CLI sends. Native tools called directly outside these routes do not publish
an lbkit delivery record.

### Task execution authority compatibility

Hosts using signed Task authority events must allow the `lbkit-task-authority`
namespace in the operator's Admiral signer enrollment. Existing Tasks and Runs
without an authority journal remain compatible. A Run with authority events
requires a reader that supports the journal. Preserve the journal when
evaluating rollback. Signed scopes and grants depend on the Task criteria and
current native identity, so a session replacement requires fresh proof while
the responsibility and default role remain available.

### Run coordinator ownership adoption

Hosts opting in to Run coordinator ownership must enroll an Admiral signer
authorized for the `lbkit-run-ownership` namespace and use aligned write-capable
launchers against the same authoritative Run storage. Signer enrollment remains
operator-controlled. Cloned hosts must have distinct OS machine identifiers
before participating. The ownership journal coordinates cooperating CLI writes
without changing OS permissions.

### Protected macOS launch verification

Use an isolated local Herdr pane and separate fictional control and business
worktrees for independent acceptance. Exercise `lb host launch` with the
actual registered wrapper and keep its final argv, policy preflight result,
native binding, and file digests in the external verification record. Check
direct editor or patch writes and descendant shell writes to business files,
Git metadata and authority files. Check writable scratch separately. A
synthetic process exercising Seatbelt and the socket verifies mechanism
behavior. Model startup, native dispatch and authorization lifecycle still
need their own acceptance evidence.

The following unit fixtures require no model account, native pane or operator
signer. They inject the dependencies in the test process only.

```sh
python -B -m unittest discover tests -p 'test_managed_host.py'
python -B -m unittest discover tests -p 'test_native_codex.py'
python -B -m unittest discover tests -p 'test_run_ownership.py'
```

For a live macOS policy probe without an account, use a disposable local
Herdr pane, omit the Codex and write-lane options, and pass `/bin/sh` to
`lb host launch` with disposable control, business and output directories.
In the child, try a direct and descendant shell write against a business
sentinel and a write to `$TMPDIR`. Compare sentinel bytes outside the child.
Check the native identity request separately when a real Agent is available.
The shell-only probe carries no native Agent identity and must refuse that
request. Keep the fixture and its evidence outside the checkout.

For native Codex acceptance, start a named Herdr server with a disposable
configuration and state directory. Create an empty pane and initialize a
fictional Run. Launch with `--codex-native-client` and the locally approved
registered wrapper. Use a neutral turn to run a fixture script that calls
`lb host request` for identity and a claim preview, attempts writes to a
disposable sentinel, writes a marker under the scratch directory, and
attempts to open the server's raw control socket. Compare the broker identity
and the preview's recipient with the Herdr native session. Check the
sentinel and scratch marker from the host. Close the frontend and check that
its identity is gone. Keep account and signer credentials out of evidence.

To exercise signed state changes independently, create a separate fixture
Run, temporary SSH key and allowed-signers file in a private scratch
directory. In the test process, inject the disposable signer registry and
synthetic native callers while retaining the normal Run writer, verification
and version checks. Sign the exact preview payload for each eligible native
recipient with the `lbkit-run-ownership` namespace. Confirm that the first
claim succeeds, its signature is rejected for the next transfer, and a
signature covering that transfer increments the term. Do not touch the
operator signer registry or add a runtime admission override.

### Recovery and scheduling adoption

Install the CLI and lb-push together. Retain existing Run and observation
history. The two queries are read-only. The host controls runtime retrieval,
live inspection and the scope of the temporary resource declaration. The
scheduler recognizes explicit parallel and gate bypass decisions in existing
Thinking grant records as described in [the CLI contract](../installable/lb-cli.md#scheduling-a-batch).
Record verified decisions through normal readiness updates. Older histories
without these decisions support proposals only for parallel work. No new
persistent state, configuration version or authority is created by a preview.

### Skill usage stream compatibility

Before recording usage in a unified Run, align all readers and writers with the
optional `skill_usage` stream described in the [domain command contract](../installable/domain-commands.md).
Older readers reject this added field. Preserve the Run and retained legacy
history during upgrades and rollback. Synchronization rebuilds document
projections without replacing attributed execution facts.

### Coordination compatibility checks

Keep the [command index](../installable/lb-cli.md#coordination-command-index),
Click help and [version sources](../installable/domain-commands.md#coordination-and-write-versions)
aligned. Verify installed relative links through the installer manifest and
exercise both layouts with synthetic inputs outside the unit suite. Preserve
the default Task list and grouped execution views. Keep external acceptance
receipts outside the package.

Install the updated Skills with their matching CLI. The optional overview
renderer uses an operator-approved local runtime selected by
`LB_OVERVIEW_RUNTIME`. The CLI performs no package installation. Check the
original presenter entry point and per-Stage fallback when changing shared
presentation code. Verify the Stacks writer and catalog builder against the
same lock and recheck workflow provenance before any continuation.

### Disposition basis adoption

New unified Markdown dispositions include their original task-text digest in
the readable Resolution line. Keep the first spaced em dash as the separator
between decision source and reason, and reserve `[task-sha256:` for the
single trailing digest. Task migration leaves unified Resolution and Resume
annotations in Markdown. Retained verified legacy records supply compatible
bases for unchanged older dispositions without rewriting them. Align write-capable
launchers before adoption. Older readers may interpret the basis as reason text
and fail to enforce applicability. Retain legacy records and verify their original
digest and readable decision before explicitly adopting a basis. Missing
provenance requires a fresh decision.
See the [disposition contract](../installable/lb-cli.md) for recovery.
