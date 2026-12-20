# lbkit

**Coordinate coding agents across repositories with a Markdown logbook.**

Keep the project plan, blockers and acceptance criteria in Git. A coordinator
can pick up where the last session left off, delegate work to other agents
and bring decisions back to you.

[Install](#install) · [Walkthrough](#a-release-in-three-steps) · [Skills](#skills) · [CLI](#cli) · [Upgrade](#upgrade) · [Docs](docs/README.md)

![The Admiral sets goals and approves decisions. The Captain maintains the Markdown logbook and sends scoped instructions to Sailors, who return results and evidence.](docs/guide/assets/overview.svg)

## Why lbkit?

- **Resume after a session ends.** Read the logbook to see what changed, which
  tasks are blocked and what can start next. Use the CLI to check dependencies
  and recover pending execution events.
- **Delegate across repositories.** The coordinator gives each executor a
  self-contained assignment. Executors can work in their own repositories
  without access to the logbook.
- **Keep release decisions in human hands.** Planning a task grants no permission
  to execute it. The coordinator checks results against the agreed criteria.
  Only the human owner can complete a human-owned task.

## A release in three steps

Suppose a service and its client need to ship a compatible API change.

> Prepare both repositories for release. Check compatibility with the old
> client and leave the production rollout to me.

| Step | What happens | What you can inspect |
| --- | --- | --- |
| **1 · Plan** | The human owner (Admiral) sets the goal. The coordinator (Captain) records the service change, client update and rollout in order. | Dependencies, acceptance criteria and who owns each task |
| **2 · Execute** | Once authorized, the Captain checks prerequisites and briefs the execution agents (Sailors). A Sailor reports that the old client fails against the new service. | The failing check, the affected task and what blocks release |
| **3 · Verify** | After a fix, the Captain checks the compatibility results and records progress. The rollout stays with the Admiral. | Evidence for completed work and the remaining human decision |

A delivered message, an idle session or a process exit tells the Captain when
to look for a result. Each task still needs its own completion check.

## Install

You need Git, Python 3.11+, [uv](https://docs.astral.sh/uv/) and
[mind-forge](https://github.com/alswl/mind-forge) (`mf`).

From the root of the Git repository that will hold your logbooks, run

```sh
git submodule add https://github.com/alswl/lbkit.git .lbkit
./.lbkit/bin/lbkit install
./bin/lb --version
```

The installer links the CLI, skills and shared documents into your repository.
Configure the agents in `lbkit.yaml`, add repository rules to `AGENTS.md` and
use `lb-scaffold` to create your first logbook. Your repository owns these
files and the optional skill recipes in `lbkit-skills.yaml`.

See the [installation guide](docs/guide/install.md) for a preview from an
existing checkout, file locations and configuration.

## Skills

Start with the question you want to answer. Each link opens the corresponding
agent instructions.

| I want to… | Skills |
| --- | --- |
| Set up a repository or start a project | [lb-init](skills/lb-init/SKILL.md) installs or refreshes lbkit. [lb-scaffold](skills/lb-scaffold/SKILL.md) creates a logbook from a workflow. |
| Plan the work and check readiness | [lb-plan](skills/lb-plan/SKILL.md) sets goals, ownership, dependencies and acceptance criteria. [lb-preflight](skills/lb-preflight/SKILL.md) checks the next step for risks and missing inputs. |
| Advance the project | [lb-push](skills/lb-push/SKILL.md) delegates, waits and verifies results. [lb-update](skills/lb-update/SKILL.md) records progress, pauses and blockers. |
| See where things stand | [lb-status](skills/lb-status/SKILL.md) gives a read-only briefing. [lb-overview](skills/lb-overview/SKILL.md) maps the full route and cross-repository handoffs. |
| Change who is working on a problem | [lb-takeover](skills/lb-takeover/SKILL.md) lets the Captain tackle a scoped problem. [lb-handback](skills/lb-handback/SKILL.md) returns it to a Sailor and checks receipt. |
| Guide an executor directly | [lb-guidance-handoff](skills/lb-guidance-handoff/SKILL.md) opens a Herdr tab with the current task context for human guidance. |
| Reuse what worked | [lb-retro](skills/lb-retro/SKILL.md) reviews feedback and skill adoption. [lb-workflow](skills/lb-workflow/SKILL.md) maintains templates. [lb-stack](skills/lb-stack/SKILL.md) finds reusable resources and records trials or verification. |
| Inspect or edit records with the CLI | [lb-cli](skills/lb-cli/SKILL.md) explains commands, write safeguards and runtime operations. |

**Changing the plan and reporting progress together?** Only `lb-plan` changes
the route. Save the authorized changes, read back the route, then use
`lb-update` to record progress. Asking for status during authorized execution
leaves that authorization in place. Pausing a task does not stop its executor.

## CLI

Run `./bin/lb` from the repository holding your logbooks. Use `--root` to
select another document root. Replace `LOG` with the path to a logbook and
`TASK_ID` with an ID from the task list.

```sh
./bin/lb log list               # Find project logbooks
./bin/lb log briefing LOG       # Review progress and blockers
./bin/lb task list LOG          # Inspect tasks, including paused work
./bin/lb task next LOG          # Find the next scheduling candidate
./bin/lb task show LOG TASK_ID  # Inspect one task
```

### Edit and synchronize

Markdown holds task identity, state, conditions and artifact references.
After an authorized edit, explicitly refresh the structured view. Read-only
queries leave it unchanged.

For an initialized logbook and an identified agent task whose result you have
verified, preview the change first. Replace the example basis with the actual
evidence and review the diff before applying it.

```sh
./bin/lb task complete LOG TASK_ID --basis 'Old and new clients passed compatibility checks' --dry-run
./bin/lb task complete LOG TASK_ID --basis 'Old and new clients passed compatibility checks'
./bin/lb log sync-state LOG --json
./bin/lb log context LOG --json
```

Document edits can return `sync_required`. Neither those edits nor
`log sync-state` requires a caller version token. **Execution and monitoring
writes still require fresh tokens from their respective contexts.** The
separate `log sync` command edits stage markers and summaries.

See [document state](docs/installable/document-state.md) for initialization,
dependencies and recovery, and [domain commands](docs/installable/domain-commands.md)
for changing task state or splitting work.

<details>
<summary><strong>Configure agents and inspect skill usage</strong></summary>

```sh
./bin/lb config check
./bin/lb config resolve --json
./bin/lb config agent list
./bin/lb config recipe list --status available
./bin/lb skill extract    # Planned skill annotations
./bin/lb skill history    # Observations from authorized sessions
```

Registry writes preview one object at a time and check the expected file
version. See [configuration and recipes](docs/installable/configuration.md).

</details>

<details>
<summary><strong>Wait for Herdr sessions and recover events</strong></summary>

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

</details>

## Upgrade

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

For legacy records, review the [run migration procedure](docs/installable/lb-cli.md#legacy-run-migration)
before converting any data. Keep documents and their state files together
when reviewing or rolling back a migration.

## Documentation

| Audience | Start here |
| --- | --- |
| Project owners | [Core concepts](docs/guide/concept.md) · [Installation](docs/guide/install.md) · [Documentation index](docs/README.md) |
| Coordinators | [Lifecycle](docs/installable/lifecycle.md) · [Coordination](docs/installable/coordination.md) · [Logbook format](docs/installable/logbook-format.md) |
| CLI users | [Command reference](docs/installable/lb-cli.md) · [Configuration](docs/installable/configuration.md) · [Document state](docs/installable/document-state.md) |
| Contributors | [Development guide](docs/dev/development.md) · [Diagram source](docs/guide/assets/overview.d2) · [Current version](VERSION) |

The installer links only the documents in `docs/installable/` into the
consuming repository’s `docs/` directory.
