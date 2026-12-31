# AGENTS.md

This file contains the development conventions for the lbkit repository itself and is not distributed to consuming repositories on install; for the collaboration template aimed at consuming repositories, see [AGENTS.template.md](AGENTS.template.md).

## Project

lbkit provides cross-repository reusable `lb-*` collaboration skills, Markdown contracts, and the `lb` CLI, installed into consuming repositories as a Git submodule; it uses Python 3.11+ and Click, with dependencies locked by uv. For background aimed at consumers, see [README.md](README.md).

## Language

lbkit is an English-first project. Write pull request titles and descriptions in English. Use English by default for commit messages, code comments, instructions and documentation. Preserve the intended language of translations, localized UI text, parser examples and test fixtures.

## Common Commands

- Unit tests: `uv run --locked python -m unittest discover tests`
- CLI self-check: `./bin/lb --help`, `./bin/lb --version`

## Structure

- `skills/lb-*/` — the `lb-*` skills; linked as consumer `.agents/skills/lb-*` on install
- `docs/installable/` — shared contract documents; linked as consumer `docs/<name>.md` on install
- `docs/` — lbkit documentation; only `docs/installable/` is installed
- [`docs/postmortem/`](docs/postmortem/README.md) — durable lessons from lbkit incidents and delivery problems
- `bin/` — the `lb` CLI launcher and `lbkit` installer
- `src/logbook_cli/` — CLI implementation
- `scripts/` — repository development and maintenance tools
- `tests/` — unittest tests

## Hard Rules

- Keep only unit tests in this repository. CLI, installer, cross-service integration and real-runtime E2E tests belong to the external verification repository. A fake external process does not turn an integrated workflow into a unit test.
- Never commit or push automatically: leave Git changes in the working tree or staging area; commit and push only when a human explicitly instructs it.
- Keep non-public product names, internal project or consuming-repository identifiers, personal site addresses, and private environment details out of repository content, including documentation, skills, evals, tests, examples, and commit messages. Use generic fictional names and reserved example domains; retain real names only when the owner has confirmed they may be public. Before preparing changes for publication, check both current content and Git history for leaks; deleting or replacing current text does not remove historical copies. Rewrite history only with explicit human authorization.
- `docs/dev/` (and repo docs generally) holds long-lived documentation only. Do not record per-round feedback processing, acceptance status, or trial-run evidence in repo docs: pointed conclusions land in contracts/skills/evals/tests, the consumer's ledger and its git history own the per-item record, and trial artifacts stay in ephemeral directories. Skill-only behavior or presentation changes do not require a matching `docs/dev/` entry; update documentation only for durable guidance or actual consumer obligations, not a change diary.
- Relative links inside `docs/installable/` and `skills/` must still resolve in a consuming repository after symlink resolution: SKILL.md uses `../../docs/installable/...`, the references subdirectory uses `../../../docs/installable/...`, and contracts referencing skills use `../../skills/...`.
- When adding a new top-level installed directory or file, update `manifest()` in `bin/lbkit` accordingly.
- On `master`, project and skill versions use `x.y.z-dev`; Python package metadata uses the equivalent PEP 440 `x.y.z.dev0`. Config schema versions describe compatibility and are independent of release suffixes. Only the human may decide and authorize version upgrades. Do not automatically bump `VERSION`, package versions, skill frontmatter versions, or config format versions when changing implementation. Report any release or compatibility implications and wait for an explicit version instruction; synchronize dependent metadata only with that instruction.
- New document edits use Markdown as SSOT and return `sync_required`; explicitly run `log sync-state` to refresh the projection. Document edits and sync do not require caller CAS. Execution and monitoring writes must still carry their own context version tokens; never bypass unknown-delivery, live identity or authorization checks.
- The consuming repository owns its logbook, `AGENTS.md`, `lbkit.yaml`, and `lbkit-skills.yaml`; do not inject new obligations into consumers through shared contracts without documenting them in docs/dev.

## Postmortems

Use [the postmortem guide](docs/postmortem/README.md) when an incident or a delivery problem yields a lesson that applies to future lbkit work. Record the observed impact, the cause, and the concrete change to make next time. Add the entry to the directory index and keep per-round evidence in the source records. Follow the repository's disclosure rules when choosing what to include or link.

## References

- [docs/dev/development.md](docs/dev/development.md) — required reading before changing contracts, skills, or the installer: link rules, install manifest, version evolution.
- [docs/installable/lb-cli.md](docs/installable/lb-cli.md) — when changing CLI behavior: command contracts and the `version_token` write rules.

## Feature planning and verification

For Spec Kit work, use the plan for the active feature branch or the directory
explicitly selected with `SPECIFY_FEATURE_DIRECTORY`. Follow the active plan's
verification workflow and keep unit tests separate from external CLI and
real-host acceptance.
