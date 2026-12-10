---
name: lb-overview
version: 0.6.1-dev
description: "Turn an existing Logbook into an end-to-end delivery overview for handoff, release or acceptance review. Use for Stage and Task maps, cross-repository sequences, delivery handoffs and human decisions. Use lb-status for current progress and lb-plan for route changes."
---

# Map the delivery route

## Read the route

Follow the consuming repository's root `AGENTS.md` and the [document read workflow](../lb-update/references/document-adapters.md#cli-invocation-in-this-repository) to resolve the target and launcher. From the approved root, run `bin/lb log route LOG --json` for Stage order, direct dependencies and `route_ref`. Use `bin/lb log context LOG --no-link-content --json` and the current Logbook Markdown for Task state and ownership. If the context option is unavailable, use the route and Markdown and report the coverage gap.

Read relevant authorized Thinking and result records for candidates, entry points, gates and handoff evidence. Apply evidence only to the route, candidate and environment it covers. Label historical evidence, proposals and unverified facts where they affect a handoff. Reconcile conflicting route and Task data against the current source before drawing dependencies.

## Present the delivery

- Lead with the delivery goal, current breakpoint or recorded outcome, and the condition for the next handoff. Summarize each Stage in route order with its responsible repository or role, deliverable and exit condition.
- For cross-repository delivery, use a sequence or swimlane view for each relevant Stage. Include only participants with an action or handoff. Label arrows with the deliverable and recipient, and attach verified tool or platform entry points to the actions that use them. Show independent verification, execution, observation and human decisions under their recorded owners. Give each gate its review input, applicable candidate or environment, and clearance condition.
- When Task detail is requested, list each Task under its Stage with its ID, recorded owner, direct prerequisites and current state. Keep unresolved owners and dependencies visible. Draw dependencies from the route graph.

## Share and verify

Default to a compact Markdown overview. Use Mermaid where the destination renders it and a text sequence or table elsewhere. For requested HTML, use an available renderer and provide a readable text fallback. Open the generated page and verify diagrams, navigation and readability at wide and narrow widths. Report verification gaps.

Keep reusable examples fictional. For shared output, include only details approved for the audience and use stable aliases to preserve relationships when redacting identifiers. Exclude credentials and raw CLI payloads. Check prose, diagrams, links and embedded HTML data for private names, URLs and local paths before delivery.

Check the overview against the current route, especially dependency direction, handoff ownership and gate conditions. Write only the requested overview artifact. Route changes belong to [lb-plan](../lb-plan/SKILL.md) and ordinary progress queries to [lb-status](../lb-status/SKILL.md).
