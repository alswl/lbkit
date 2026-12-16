# Stacks source model

## Layout and ownership

`stacks/catalog.yaml` is required once the directory exists. `stacks/cards/` may be absent or empty. A card is a direct child `cards/<id>.md`. Directories, other entries and invalid names inside `cards/` are errors, except ordinary dotfiles, which are ignored unless named as a source. Auxiliary docs belong outside `cards/`. A present `README.md` is consumer prose except for its managed region. `index.json` is wholly generated. Paths throughout the CLI are repository-relative POSIX paths.

Parse strict UTF-8 and exactly one YAML mapping per catalog or front matter, with no BOM, duplicate keys, aliases, anchors, custom tags, merge keys or unknown fields. Require YAML 1.2 booleans and typed scalars. IDs, provider and tags are ASCII slugs matching `[a-z0-9]+(?:-[a-z0-9]+)*`. Human strings are single-line, nonblank, trimmed, and free of control characters. Examples are LF. Markdown outside edited regions may use LF or CRLF and survives byte for byte.

## Catalog and card

```yaml
schema_version: 1
logs:
  meadow: projects/meadow/main.md
  harbor: projects/harbor/main.md
```

Both keys are required. `logs` is a mapping of immutable consumer-assigned slugs to unique repository-relative existing regular `.md` files outside `stacks/` and `.lbkit/`. The consumer attests that each is the main Logbook. Registration does not depend on Run initialization, sidecars, synchronization or project inference. For relocation, keep the slug and update its path in the same consumer change. Never reuse a retired slug for another Logbook. A missing old path fails validation until the registry is repaired. Duplicate paths, including hard-linked aliases, are invalid. Remove unused registry entries only after removing any references. Log contents are never parsed or edited by Stacks.

```markdown
---
id: pine-relay
title: Pine Relay
summary: Routes local events.
aliases: [wood relay]
provider: pine-labs
tags: [events]
related: []
adoption:
  adopted: true
  lightweight: true
  event_driven: true
resources:
  - kind: docs
    label: Handbook
    target: https://docs.example.org/relay
uses:
  - log_id: meadow
    status: verified
    evidence: Recorded successful delivery.
---
# Pine Relay

Consumer notes.
```

All displayed fields are required. Arrays may be empty. `id` must equal the filename stem and is the durable card key. Title and summary explain the card, aliases are search terms, provider identifies the publisher, tags are filter keys, and related gives exact existing card IDs without self references or duplicates. Tags are unique. Normalized aliases are unique across all cards, including within a card, and may not collide with any card ID. Title duplication is allowed. Filename or ID replacement creates a new identity and requires its related links to be edited explicitly. Front matter opens on the first line with `---` and closes at the next standalone `---`.

Adoption booleans express the consumer's current operational assessment. They are required and never inferred from uses. Each resource has the three fields shown. Its identity is `(kind,target)` within the card. `kind` is `docs`, `repo`, `skill` or `cli`. Docs accept an HTTPS URL or existing local file, repo accepts HTTPS or an existing local directory, skill accepts a slug, and cli accepts a space-separated sequence of ASCII command words matching `[a-zA-Z0-9][a-zA-Z0-9_-]*` each. HTTPS requires an ASCII DNS hostname, no credentials, whitespace or control characters, and valid percent escapes. External availability, Skill installation and CLI executability are outside validation. No resource is opened or executed.

Local resource targets use root-relative paths without leading slash, backslash, empty, dot or parent segments, percent encoding, fragments or query strings. Reject symlinks in source, target and in-repo link traversal and refuse paths outside the checkout. Reject multiple hard links on writable files. Inspect Markdown link and image destinations (including reference-style links) in card bodies and the hand-written README using a CommonMark parser. Resolve local links relative to the containing file. Allow parent segments only while staying in the checkout. Decode percent escapes once for Markdown links, allow fragment-only references and validate existing local paths without verifying anchors. Allow HTTPS for external links with the same syntax rules. Ignore fenced examples and inline code. Raw HTML is consumer prose with no link validation.

## Evidence and scoring

A use is keyed by `(card id, log_id)`. Each list item has exactly the three fields shown. `status` is `trial` (an actual trial without a currently established passing verification) or `verified` (an observed passing verification). `evidence` is a short factual statement citing what was observed and may include a locator as plain text. The verified target is the current use, not a rank retained forever. A new failed or inconclusive rerun supersedes a prior pass only when explicitly authorized and observed. Unexecuted plans and absent evidence do not create a row. Repeat identical evidence without editing. Update changed evidence in place and reject duplicate rows. There is no attempt history in the card.

Evaluate the following in descending order of score. Counts are distinct registered main Logbooks after validation and each verified row counts as one use.

| Score | Condition |
| --- | --- |
| 5 | Three or more verified uses |
| 4 | Two verified uses |
| 3 | One verified use |
| 2 | Zero verified uses and at least two trials |
| 1 | Zero verified uses and exactly one trial |
| 0 | No uses |

`ready = adopted AND lightweight AND event_driven AND verified_count > 0`. Multiple trials do not satisfy the fourth predicate. Replacing a verified row can reduce maturity and change readiness. Keep results distinct when multiple cards refer to one Logbook.
