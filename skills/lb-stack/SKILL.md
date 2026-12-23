---
name: lb-stack
version: 0.6.1-dev
description: Find local Stacks cards and resources, or update one authorized trial or verification on a card and refresh its generated catalog.
---

# Use Stacks metadata

Work from the consumer repository root. Use `cat docs/stacks.md` to read the installed contract before calling the consumer's `./bin/lb`. The [source contract](../../docs/installable/stacks.md) is the repository entry point. Use `stack find [QUERY] --json` with the requested filters, then `stack resources ID --json` for actual entry points. Report card IDs, repository-relative paths and current evidence. Distinguish missing, empty, no match and invalid data. Open the selected card when the user needs implementation steps, acceptance
criteria or applicability. Ordinary Markdown links provide context. Queryable
entries come from the explicit resource block and compatible YAML declarations.
Read a declared local file URI as syntax-only card information. Keep its
address out of shared reports and do not probe or open the target. Consumers
choose what to adopt. Reading and explaining never writes, builds or follows external resources.

## Update a use

1. Confirm the current request authorizes editing this card for this main Logbook and refreshing the generated outputs. Require an exclusive edit window for the card and README. If authorization, evidence, or identity is unclear, report the gap and stop. An authorization to read or propose changes admits no edit.
2. Run `./bin/lb stack check --json`. Proceed only for `ok` or `stale`; verify the exact card ID and the registered main Logbook slug and path in current source. Read the authorized evidence. Use `trial` for an actual trial without a pass and `verified` for an observed pass. Do not create evidence for a planned trial or retain an old pass after an explicitly authorized superseding failed rerun. Preserve the factual wording the caller supplies.
3. Run `./bin/lb stack use CARD --log-id ID --status trial --evidence TEXT --dry-run --json` with the factual status and evidence. Review the exact diff. Apply the same arguments replacing `--dry-run` with `--expect-preview TOKEN`. On conflict stop and review a fresh preview. Never force an overwrite.
4. Read back the card and report saved, unchanged and `sync_required` separately. If stale, run `./bin/lb stack build --json`, then `./bin/lb stack check --json`. After failure keep the saved source and retry only the outstanding build or check. Never edit the main Logbook.
