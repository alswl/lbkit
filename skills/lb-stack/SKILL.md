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
3. Capture the original card bytes. Construct the replacement in memory. In the top-level `uses` value only, update the existing row keyed by `log_id` or append one new row. Preserve other uses, the front matter outside that value, and the Markdown body byte-for-byte. Quote evidence as a YAML string so punctuation is literal. An identical row needs no save. Decode both front matter mappings to verify their types and confirm that only the selected row changes. Validate against the contract, including the registered slug and duplicate checks.
4. Save atomically using a local tool or a short Python operation when the tool does not offer atomic preimage checking. Open `stacks/cards` and its components beneath the consumer root without following symlinks. Require a regular single-link source file. For Python, open directories with `O_DIRECTORY | O_NOFOLLOW`, use directory-relative file operations, stage with `O_CREAT | O_EXCL | O_NOFOLLOW` in the same directory, preserve mode, flush and fsync. Immediately before `os.replace`, verify the current source identity and bytes against the captured preimage and confirm the directory binding. Fsync the containing directory after replacing. Remove your staging file on ordinary failure. Stop on mismatch or ambiguous ownership. Never write into the installed submodule.
5. Read back and verify the exact result and one row for the registered slug. Report the saved card as `sync_required` until projection is refreshed. Run `./bin/lb stack build --json` and, on success, `./bin/lb stack check --json`. Report the observed commands and current outcome. If saving succeeded and build or check failed, report the saved card and the outstanding repair. A retry starts by rereading the source. Stacks does not edit a main Logbook or synchronize its Run state.
