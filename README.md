# lbkit

English | [简体中文](README.zh-CN.md)

Reusable Logbook coordination skills, Markdown contracts, and the `lb` CLI for human–agent collaborative delivery. Current version: see [VERSION](VERSION) (`bin/lb --version`). See [CHANGELOG.md](CHANGELOG.md) for release history.

## Overview

**lbkit** is a shared kit that gets mounted as a `.lbkit` Git submodule in a consuming repository. It provides the coordination skills, document contracts, and CLI that let a human owner, a coordinator agent, and executor agents deliver real projects through a plain Markdown **logbook** — the single source of scheduling truth.

- **Admiral (human)** — owns goals, risk acceptance, and irreversible decisions
- **Captain (coordination agent)** — maintains goals/routes, dependencies, dispatch and progress; personally executes scoped difficult work through takeover
- **Sailors (execution agents)** — accept self-contained instructions, perform implementation, investigation, testing or review, and return observations without Logbook access

![A release workflow creates a project logbook. The Captain coordinates API, web and QA work across repositories. Agents can roll out within their authorization. The Admiral intervenes only when needed.](docs/guide/assets/overview.svg)

Captain checks completion against the agreed result and applicable executor evidence. Authorization boundaries and human checkpoints remain explicit: plans do not authorize execution, and agents cannot complete human-owned items. They can record when human review starts.

Tasks support direct completion, visible pause/resume and blockers without a compulsory Run or result form. Replacing a Task archives its history and updates explicitly mapped dependencies atomically. Herdr provides verified session open/close and bounded multi-target waiting; runtime idle, exit or message delivery never completes a Task.

**Example — releasing a service and its client.** With testing and rollout already authorized, the Captain coordinates the release across repositories. Sailors test the old client against the new service, fix any incompatibilities and rerun the checks. Once the Captain verifies the results, a Sailor deploys and reports service health. The Admiral steps in only when needed, for example if a fix would break compatibility beyond the agreed scope.

## Install

Follow the [installation and upgrade guide](docs/guide/install.md). You need Git, Python 3.11+, uv and [mind-forge](https://github.com/alswl/mind-forge) (`mf`).

From the root of the Git repository that will hold your logbooks, run

```sh
git submodule add https://github.com/alswl/lbkit.git .lbkit
./.lbkit/bin/lbkit install
./bin/lb --version
```

## Skills

![Create a logbook from a workflow, prepare, execute and verify. Rework failed checks or proceed to authorized rollout and verify service health. Approved lessons can improve future templates without changing existing projects.](docs/guide/assets/delivery.svg)

| Skill | Role |
|---|---|
| [lb-init](skills/lb-init/SKILL.md) | Install or refresh lbkit; maintain host configuration and reusable skill recipes |
| [lb-cli](skills/lb-cli/SKILL.md) | Discover and use CLI commands, guarded writes, confirmed human task states and Herdr operations |
| [lb-scaffold](skills/lb-scaffold/SKILL.md) | Create a workflow instance logbook for a real project |
| [lb-workflow](skills/lb-workflow/SKILL.md) | Create and refine reusable workflow templates without rewriting existing instances |
| [lb-plan](skills/lb-plan/SKILL.md) | Create or change the route: goals, Tasks, order, dependencies, planned responsibility, skills and acceptance criteria |
| [lb-preflight](skills/lb-preflight/SKILL.md) | Preview the concrete next step and record actual preparation, risks and gaps |
| [lb-push](skills/lb-push/SKILL.md) | Execute, delegate, wait, check results and continue within granted authorization |
| [lb-takeover](skills/lb-takeover/SKILL.md) | Captain personally resolves a scoped difficult problem |
| [lb-handback](skills/lb-handback/SKILL.md) | Return execution to Sailor with verified receipt |
| [lb-guidance-handoff](skills/lb-guidance-handoff/SKILL.md) | Open a Herdr tab with the current Task context for direct human guidance |
| [lb-update](skills/lb-update/SKILL.md) | Record current facts, results and Task state while preserving the route; reread human edits without writing by default |
| [lb-status](skills/lb-status/SKILL.md) | Report current status without writes or cleanup |
| [lb-overview](skills/lb-overview/SKILL.md) | Map the full delivery route, cross-repository handoffs and human decisions |
| [lb-retro](skills/lb-retro/SKILL.md) | Consolidate cross-logbook lessons, feedback and skill adoption |
| [lb-stack](skills/lb-stack/SKILL.md) | Find reusable resources and record trials or verification on Stacks cards |

Only `lb-plan` changes the route. Pause/resume and actual blockers are state updates handled by `lb-update`; they do not authorize bypassing dependencies or reassigning work. A mixed request applies its authorized planning changes first, reads back the saved route, then updates progress against the current conditions. Existing explicit decisions need no repeated confirmation.

```mermaid
flowchart LR
    Route["Route + progress request"] --> Plan["lb-plan"]
    Plan --> Read["Read saved route"]
    Read --> Update["lb-update"]
    Facts["Current facts or Task state"] --> Update
    Update --> Log["Save Markdown, then sync state"]
```

The planning branch applies when a request changes the route and updates progress together. A request only to reread human edits defaults to read-only alignment.

Status questions during authorized execution do not revoke that authorization: the caller answers read-only and continues. Explicit pause, blockers and human gates still govern advancement.

### Configuration and recipes

`lbkit.yaml` holds settings and launchable agents; `lbkit-skills.yaml` holds the
repository's work-type skill recipes, which may name skills from any source. Use
`lb config show/check/resolve`, `lb config agent`, and `lb config recipe`.
Registry writes change one object with an expected file version and a preview.
See the [configuration contract](docs/installable/configuration.md) for the model,
lifecycle and examples. Agent bindings remain runtime data;
actual skill usage belongs in Thinking.

## CLI

Run the CLI from the consuming repository root with `bin/lb`; it treats the current directory as the document root unless `--root` is supplied.

```sh
bin/lb log list                           # locate project logbooks
bin/lb log context LOG --json             # current document and sync state
bin/lb log briefing LOG                   # review progress and blockers
bin/lb log check LOG                      # validate one logbook
bin/lb task list LOG                      # inspect Tasks, including paused work
bin/lb task next LOG                      # show the next scheduling candidate
bin/lb task show LOG TASK_ID              # inspect an identified Task
bin/lb config recipe list --status available
bin/lb config resolve --json
bin/lb config agent list
bin/lb skill extract                      # planned Task skill annotations
bin/lb skill history                      # authorized session skill observations
```

Register Task identities before using semantic lifecycle actions. For a completion already supported by the agreed criteria and evidence, preview the change first. Replace `LOG` with the logbook path, `TASK_ID` with the Task ID and the example basis with your evidence.

```sh
bin/lb task complete LOG TASK_ID --basis 'Applicable executor result checked' \
  --dry-run --json
```

Inspect the preview, then repeat without `--dry-run` to apply the authorized change. When an edit returns `sync_required`, refresh the structured view after the edit batch.

```sh
bin/lb log sync-state LOG --json
bin/lb log context LOG --json
```

`task pause/resume/block/unblock/cancel/reopen` update existing Task state; pausing a Task does not stop its executor. `task migrate` previews explicit legacy mappings, and `task split` requires reference mappings for identified replacements. See the [domain commands](docs/installable/domain-commands.md) and [CLI reference](docs/installable/lb-cli.md) for arguments and protections.

[Markdown is authoritative](docs/installable/document-state.md#read-and-edit) for Task content and state. Document edits and `log sync-state` require no caller version token. Registry, execution and monitoring writes still need current tokens from their respective contexts. Runtime operations also verify their target identities and report partial outcomes; external effects are not a file transaction.

### Choose a runtime

Herdr is the default. To opt in to Orca, set `settings.runtime.adapter: orca` in `lbkit.yaml`. lb uses the official local Orca CLI. Set `settings.runtime.orca.cli_command` to its absolute path, use the per-process `ORCA_CLI_COMMAND` override, or put `orca` on PATH. Configured launch also requires an explicit Orca mapping on the agent entry. See the [configuration contract](docs/installable/configuration.md).

From the consuming repository root, these commands inspect the build, resolve configuration and show command help without starting either runtime or changing project state.

```sh
bin/lb --build-identity
bin/lb config resolve --runtime orca --json
bin/lb agent herdr --help
bin/lb agent orca --help
```

A Captain can dispatch tasks in the same Logbook to different Sailors in Herdr and Orca. Task send follows each verified target binding. An authorized Herdr Captain can dispatch to a local Orca Sailor through the [Orca notification protocol](docs/installable/lb-cli.md#orca-notification-transport). An authorized Orca caller can dispatch to a Herdr Sailor through the [one-operation bridge](docs/installable/lb-cli.md#authorize-one-orca-to-herdr-operation) with a live managed Herdr coordinator. Both paths require verified native identities and local runtime access. Existing Run authority still applies.

For discovery or delivery failures, check the resolved configuration and build identity, then verify the native session and Task binding. Reconcile an unknown send using its original operation before retrying. See [Orca binding and inspection](docs/installable/lb-cli.md#local-orca-task-binding-and-inspection) and the [Herdr workflow](skills/lb-push/references/herdr.md).

### Herdr waiting

Use managed Observation for durable event recovery. Read context first; configure
only when targets are absent or changed, after the existing listener has exited:

```sh
bin/lb agent observation context LOG --json
bin/lb agent observation configure LOG --input-file targets.json --expect-version TOKEN
bin/lb agent observation context LOG --json
bin/lb agent wait --log LOG --timeout 45 --expect-version FRESH_TOKEN
```

Replace LOG and token placeholders with the actual logbook and the version_token
from each preceding context read. targets.json contains `{"targets": [...]}` with
complete verified bindings. Claude Code prefers native Monitor running the wait
command with `--stream`; foreground wait is the fallback. Follow the
[Herdr workflow](skills/lb-push/references/herdr.md#wait-and-continue) for setup and
handling. Read fresh context on notification to recover unresolved Events and
pending Answers. Observations never complete business Tasks.

Legacy `bin/lb agent wait --input-file wait.json --timeout 45 --json` remains
read-only. Preserve its complete next_input, including unresolved_events; this raw
mode has no managed persistence or listener ownership guarantee.

```mermaid
sequenceDiagram
    participant C as Captain
    participant W as lb agent wait
    participant H as Herdr
    C->>W: Configured Observation + fresh token + timeout
    loop Within the shared deadline
        W->>H: Read state / bounded native wait
        H-->>W: State + session identity
    end
    W-->>C: Persisted event notification / wait result
    opt An event needs attention
        C->>W: Read fresh Observation context
        C->>H: Read the relevant executor reply
        Note over C: Check the Task result before updating progress
    end
```

The process waits between observations; the model handles the returned events. An observation may indicate a blocker or an identity gap, rather than a completed business result. See the [wait service](src/logbook_cli/services/agent_wait.py) and [observation reducer](src/logbook_cli/wait_state.py).

### Admiral guidance handoff

When Admiral explicitly asks to guide a Sailor directly, Captain can transfer
operator focus to that Sailor's verified local Herdr pane. The hold pauses that
Captain's advancement across runs and repositories under the same local operator
profile. Admiral signs the return, then the original Captain reconciles the
conversation and records the recovered guidance on the bound Task before resuming.

Before starting, use a synchronized Task with a current local Herdr Sailor
binding and a verified Sailor readiness receipt. Align all write-capable
launchers under the same local operator profile and enroll an OpenSSH signing
key under Admiral's exclusive control. Run `bin/lb agent guidance-handoff --help`
to discover the commands. Follow the [handoff skill](skills/lb-guidance-handoff/SKILL.md)
and [CLI handoff reference](docs/installable/lb-cli.md#captain-guidance-handoff)
for enrollment, starting the hold, signed return and recovery.

### Stacks metadata

Opt in from the consuming repository root by creating `stacks/catalog.yaml`
and adding Markdown cards under `stacks/cards/`. The catalog registers main
Logbooks for card evidence, and cards describe tools, resources and observed
trials or verifications. Run these commands from the consuming repository root
after adding cards. Replace `CARD_ID` with an ID returned by `find`.

```sh
bin/lb stack find
bin/lb stack resources CARD_ID
bin/lb stack check
```

`find` lists matching cards, `resources` lists their entry points, and `check`
validates the source and reports stale generated outputs. Run `bin/lb stack build`
to refresh `stacks/index.json` and the managed section of `stacks/README.md`.
The rest of that README stays consumer-owned. See the [Stacks contract](docs/installable/stacks.md)
for catalog and card examples, query filters and evidence rules.

### Upgrading consumers

Consumers choose an exact submodule revision, then rerun the installer. From the consuming repository root:

```sh
git -C .lbkit status --short
git -C .lbkit fetch origin
git -C .lbkit switch --detach TARGET_REV
./.lbkit/bin/lbkit install --dry-run
./.lbkit/bin/lbkit install
./bin/lb --version
```

Resolve any local changes before switching; replace `TARGET_REV` with the chosen fetched commit or tag. Review and commit the `.lbkit` pointer change in the consuming repository to pin the upgrade. The [installer](bin/lbkit) refreshes locked dependencies, shared links and missing templates. It merges AGENTS template updates with a verified baseline and applies a checked diff while preserving local additions. Dry-run previews the patch; conflicting edits refuse, and a missing baseline is reported for manual reconciliation. It does not fetch newer code or overwrite existing host configuration.

Review the [legacy run migration guide](docs/installable/lb-cli.md#legacy-run-migration) before converting legacy records. Keep consumer documents and their state files together when reviewing or rolling back a migration.

## Shared contracts (installed into consuming repositories)

Start at the [documentation index](docs/README.md) for user guides, contributor documentation and reference navigation. Only `docs/installable/` is distributed to consuming repositories, under their existing `docs/` paths.

- [Lifecycle & skill entries](docs/installable/lifecycle.md)
- [Coordination contracts](docs/installable/coordination.md)
- [Logbook format](docs/installable/logbook-format.md)
- [Configuration & runtime adapters](docs/installable/configuration.md)
- [`lb` CLI reference](docs/installable/lb-cli.md)

## lbkit development

Documentation for developing lbkit itself — not installed into consuming repositories:

- [Development guide](docs/dev/development.md)

The [core concepts](docs/guide/concept.md) explain Logbook → Stage → task, three roles and machine/session scheduling. Human-readable status stays in the briefing or existing CLI queries; writes create no TODO companion. Business originals/checks follow host rules, with no mandatory evidence/source index.
