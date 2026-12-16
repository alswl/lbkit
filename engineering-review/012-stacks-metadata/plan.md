# Implementation plan for Stacks metadata

**Specification** · [spec.md](spec.md)

**Review order** · [data model](data-model.md), [CLI](contracts/cli.md), [build](contracts/build.md), [Skill](contracts/skill.md), [independent verification](quickstart.md), [tasks](tasks.md)

## Summary

Add an optional, local Stacks metadata service to the installed lb CLI. Consumers own their source and choose their own query policies. Use one parser and projection across all four commands. Keep the official Skill responsible for authorized evidence edits.

## Technical context

Python 3.11+, Click, ruamel YAML in strict YAML 1.2 mode, and a proposed CommonMark token parser as detailed in [research](research.md). Local durable build targets POSIX macOS and Linux filesystems supporting advisory directory locking and atomic rename. Text and JSON share typed results. Use shared Click root option, canonical root resolver and exit dispatch. Keep domain failures in a Stacks-specific envelope. No workflow dependencies, config switches, state database, runtime transport or external network dependencies for operations.

## Constitution check

The local Spec Kit constitution is an unfilled template. Apply repository AGENTS.md and the development guide. Source and projection have explicit ownership. Execution and monitoring authorization and version rules remain in their existing domains. Unit coverage belongs in lbkit and installed workflows and real model acceptance belong to independent verification. The installed contract must be reachable from either Skill loader path. This optional feature gives consumers no migration or setup obligation. Version decisions are owned by the maintainer.

## Structure

| Planned path | Responsibility |
| --- | --- |
| `src/logbook_cli/services/stacks.py` | Source snapshot, parsing, link and identity validation, query and score derivation |
| `src/logbook_cli/services/stack_build.py` | Pure projection rendering, byte comparison and bounded publication |
| `src/logbook_cli/commands/stack.py`, `src/logbook_cli/cli.py` | Click group, envelopes and text, existing launcher registration |
| `tests/test_stacks.py`, `tests/test_stack_build.py` | Unit coverage of individual parser, scorer, filter and publisher components |
| `skills/lb-stack/SKILL.md`, `skills/lb-stack/evals/evals.json`, `skills/lb-stack/evals/rubric.md` | Installed behavior and fictional eval definitions |
| `docs/installable/stacks.md`, `docs/installable/lb-cli.md` | Durable consumer contracts and CLI navigation |
| `docs/guide/install.md`, `docs/dev/development.md` | Installed entry points and durable ownership/verification guidance |
| `pyproject.toml`, `uv.lock` | Direct parser dependency and locked metadata |

Existing installer discovery enumerates Skill directories containing SKILL.md and installed Markdown contracts. No manifest change is needed for these paths. Installer conflict handling and dry-run apply as usual. No installer creation of `stacks/` or seeding of its data.

## Delivery and verification

The task list is a work order for after the maintainer explicitly releases implementation. The design review is the sole manual transition into implementation. Implement foundations first, then read queries, projection, and Skill. Run component checks and freeze an implementation candidate. Independent verification pins its Git SHA and runtime identity and follows [quickstart](quickstart.md). An assertion with missing evidence remains uncovered. A test failure flows back to the implementation owner. Record acceptance evidence in the external verification workspace.

Release impact is additive CLI, installable contract, Skill and schema version 1 for opted-in repositories. Existing consumers can upgrade their submodule and run the installer normally. Review decisions are the registry identity, coverage thresholds and POSIX publication model. Any release metadata change remains a separate maintainer decision.
