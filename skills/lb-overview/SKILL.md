---
name: lb-overview
version: 0.6.1-dev
description: "Turn an existing Logbook into an end-to-end delivery overview with Mermaid diagrams for handoff, release or acceptance review. Use for Stage and Task maps, cross-repository sequences, delivery handoffs and human decisions. Use lb-status for current progress and lb-plan for route changes."
---

# Map the delivery route

## Read the route

Follow the consuming repository's root `AGENTS.md` and the [document read workflow](../lb-update/references/document-adapters.md#cli-invocation-in-this-repository) to resolve the target and launcher. From the approved root, run `bin/lb log route LOG --json` for Stage order, direct dependencies and `route_ref`. Use `bin/lb log context LOG --no-link-content --json` and the current Logbook Markdown for Task state and ownership. If the context option is unavailable, use the route and Markdown and report the coverage gap.

Read relevant authorized Thinking and result records for candidates, entry points, gates and handoff evidence. Apply evidence only to the route, candidate and environment it covers. Label historical evidence, proposals and unverified facts where they affect a handoff. Reconcile conflicting route and Task data against the current source before drawing dependencies.

## Required output

1. **Summary.** State the delivery goal, current breakpoint or recorded outcome, and the condition for the next handoff.
2. **Mermaid.** Include at least one diagram for every overview. Use a `flowchart` for a simple route and a `sequenceDiagram` for each Stage with cross-repository handoffs. Draw dependency arrows from the route graph. Give each participant an action or a handoff and label handoff arrows with the deliverable. Attach verified tool or platform entry points to the actions that use them. Show independent verification, execution, observation and human decisions under their recorded owners.
3. **Stage table.** List Stages in route order with the responsible repository or role, deliverable and exit condition. At each human gate, name the review input, applicable candidate or environment, and clearance condition. When Task detail is requested, add Task IDs, recorded owners, direct prerequisites and current states under the corresponding Stage. Keep unresolved facts visible.

## Share and verify

Default to a compact Markdown overview with fenced Mermaid blocks. For a destination without Mermaid rendering, deliver the Mermaid source with a rendered diagram or readable text sequence. For requested HTML, include the Mermaid diagrams and a readable text fallback. Where a renderer is available, verify that every diagram renders. Open requested HTML at wide and narrow widths to check readability and any navigation. Report verification gaps.

Keep reusable examples fictional. For shared output, include only details approved for the audience and use stable aliases to preserve relationships when redacting identifiers. Exclude credentials and raw CLI payloads. Check prose, diagrams, links and embedded HTML data for private names, URLs and local paths before delivery.

Check the overview against the current route, especially dependency direction, handoff ownership and gate conditions. Write only the requested overview artifact. Route changes belong to [lb-plan](../lb-plan/SKILL.md) and ordinary progress queries to [lb-status](../lb-status/SKILL.md).
