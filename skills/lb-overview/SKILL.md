---
name: lb-overview
version: 0.6.1-dev
description: "Turn an existing Logbook into an end-to-end delivery overview with Mermaid diagrams for handoff, release or acceptance review. Use for Stage and Task maps, cross-repository sequences, delivery handoffs and human decisions. Use lb-status for current progress and lb-plan for route changes."
---

# Map the delivery route

## Read the route and map the Activities

Follow the consuming repository's root `AGENTS.md` and the [document read workflow](../lb-update/references/document-adapters.md#cli-invocation-in-this-repository) to resolve the target and launcher. From the approved root, cross-check the current Logbook Markdown, `bin/lb log route LOG --json`, and `bin/lb log context LOG --no-link-content --json`. Use the route for Stage order, direct dependencies and `route_ref`. Compare it with the Markdown and context for current Task state, recorded roles and actual owners. If the context flag is unavailable, use the route and Markdown and state which facts the restricted read could establish. Keep the fallback read-only and skip default context and other commands that might read linked target bytes.

Read relevant authorized Thinking and result records for candidates, entry points, gates and handoff evidence. Use evidence only for the action, candidate and environment it covers. Label historical evidence and proposals where they affect a handoff. For conflicting or missing sources, state what could not be reconciled or checked and keep the affected fact unverified. Resolve dependency direction against the direct prerequisites before drawing.

Before drawing, make a reviewable mapping with one row per Activity. Record its Stage, initiator, recipient, action or deliverable, status, source locator and known Skill, CLI or platform entry point. Use the same mapping throughout the overview. Mark an Activity completed only with applicable evidence. Mark a known future action as planned and an asserted outcome without settled evidence as unverified. Keep an unknown owner or recipient visible without assigning it a lane or implying a handoff. Attach planned tools to the planned actions they support and cite execution evidence for any claimed use.

## Choose the requested output

- **Full overview.** Include a summary of the delivery goal, current breakpoint or recorded outcome, and next handoff condition. Include a Stage table in route order with the responsible repository or role, deliverable and exit condition. At human gates include the review input, applicable candidate or environment, and clearance condition. When Task detail is requested, include Task IDs, recorded owners, direct prerequisites and current states under their Stages. Keep unresolved facts visible.
- **Diagrams only.** Use one page H1 and one H2 with its corresponding diagram for every route Stage, in route order. Use only the Stage headings at H2. Place shared explanations in an existing diagram legend or note, and Stage-specific dependencies, conditions and evidence gaps in the corresponding diagram or its legend or note. Keep the Activity mapping and verification notes in authorized review material if retained.
- **Mermaid in either mode.** Use a `flowchart` for a simple route and a `sequenceDiagram` for each Stage with cross-repository handoffs. In diagrams-only mode a simple Stage still gets its own diagram. Draw direct dependency arrows from prerequisite to dependent where both endpoints appear. Name an out-of-diagram prerequisite in the dependent Stage's diagram.

## Draw Stage sequences

- Declare the participating lanes explicitly in left-to-right order: Admiral, Captain, Sailors, then platforms. Use only people, Agents and platforms. Use Mermaid `actor` for a human figure, a robot icon with the Agent name (for example, a robot glyph in a `participant` alias), and a plain `participant` rectangle for a platform. Label lanes with the direct role, person's name or platform name. When Agents are assigned by repository, label each Agent with its repository name. Repositories and environments have no separate lanes. Use a native Mermaid `box` for multiple participants in the same role group and leave singleton groups unboxed.
- Draw one message for each mapped handoff or action with known endpoints. Label the message with the action or deliverable, readable status, and any relevant verified or planned entry point. Show the actual owners of decisions, independent verification, execution and observation. Where the route includes opening a PR, merging it, and creating a tag, show three distinct arrows, each from its actual responsible person or Agent to the platform handling that action. Show deployment to an environment, publication, observation and verification as actions.
- Use native `loop` blocks for per-PR work and phased rollout batches where the route supports them. Use `alt` for evidenced alternatives, `opt` for evidenced optional actions, and `break` for a recorded stop or abort condition. A Stage can use both `alt` and `opt` when supported. Put only the messages governed by each condition or repetition inside its block. Preserve scope and status when a repeated Activity has mixed outcomes. Show a verified instance and the pending or unverified remainder separately when necessary.
- Apply status color to each Activity's message line, arrowhead and label together. Use green for evidence-confirmed completion and gray for planned or unverified work. Retain textual statuses for accessibility and for hosts that render standard Mermaid with their own palette. Use color that contrasts with the actual diagram background. Lane and fragment styling identify structure independently of Activity status.

## Render Activity colors

Standard Mermaid sequence syntax has no portable per-message color setting. Use an approved, controlled renderer to deliver the colored view. In ordinary Mermaid hosts keep the message statuses in text. If supported by the destination and requested format, provide the approved colored rendering alongside the Mermaid source.

The following fictional example uses Mermaid 12.3.0 with the classic look, default theme, and plain, unique, single-line message labels. Use short stable Activity keys in labels when actions repeat. Match the rendered message against the Activity's exact label and endpoints before coloring. Keep the notes and native fragment boxes outside the message mapping.

```mermaid
sequenceDiagram
    actor A as Admiral
    actor C as Captain
    box Sailors
        participant L as 🤖 amber-kite
        participant M as 🤖 velvet-fern
    end
    participant P as Cedar Forge
    A->>C: Done · Clear the review gate
    loop For each PR
        L->>P: Done · Open PR
        M->>P: Unverified · Record review
        alt Review accepted
            C->>P: Planned · Merge PR
        else Changes requested
            M->>L: Planned · Return review notes
        end
    end
    C->>P: Planned · Create tag
    loop For each rollout batch
        L->>P: Planned · Deploy batch
        opt Observe extended metrics
            M->>P: Planned · Read metrics
        end
        break Error budget exceeded
            C->>P: Planned · Halt rollout
        end
    end
```

In a controlled HTML preview, load the approved pinned Mermaid module. Initialize with `{ startOnLoad: false, securityLevel: "strict", theme: "default", look: "classic" }`. Use `await mermaid.render(diagramId, source)` with a unique `diagramId`. Insert its returned `svg` in the preview and pass the resulting SVG element and the reviewed Activity rows to the function below. The selector and adjacency checks are specific to the pinned SVG layout. Feed this recipe ordinary `->>` and `-->>` messages with local marker references. If a check fails, keep the readable statuses and report that color is unverified until the renderer mapping is checked.

```javascript
function colorActivities(svg, activities) {
  const lines = [...svg.querySelectorAll('[data-et="message"]')];
  const labels = [...svg.querySelectorAll('text.messageText')];
  if (lines.length !== activities.length || labels.length !== lines.length) {
    throw new Error("Activity count differs from the rendered message count");
  }

  const byLabel = new Map(activities.map(activity => [activity.label, activity]));
  if (byLabel.size !== activities.length) throw new Error("Duplicate Activity labels");

  const seen = new Set();
  const changes = lines.map((line, index) => {
    const label = line.previousElementSibling;
    const activity = label === labels[index] && byLabel.get(label.textContent.trim());
    const markerId = /^url\(#([\w-]+)\)$/.exec(line.getAttribute("marker-end"))?.[1];
    const marker = markerId && svg.getElementById(markerId);
    if (!activity || seen.has(activity) || line.dataset.from !== activity.from ||
        line.dataset.to !== activity.to || line.hasAttribute("marker-start") ||
        marker?.localName !== "marker" || marker.children.length !== 1 ||
        marker.firstElementChild.localName !== "path") {
      throw new Error("Cannot map the Activity to one rendered arrow and label");
    }
    seen.add(activity);
    const tip = marker.cloneNode(true);
    tip.id = `${svg.id}-activity-${index + 1}`;
    if (!svg.id || svg.getElementById(tip.id)) throw new Error("Duplicate or missing SVG ID");
    const color = activity.status === "completed" ? "#166534" : "#4b5563";
    return { line, label, marker, tip, color };
  });

  for (const { line, label, marker, tip, color } of changes) {
    line.style.setProperty("stroke", color, "important");
    label.style.setProperty("fill", color, "important");
    tip.firstElementChild.style.setProperty("fill", color, "important");
    tip.firstElementChild.style.setProperty("stroke", color, "important");
    marker.after(tip);
    line.setAttribute("marker-end", `url(#${tip.id})`);
  }
}
```

For example, the row for opening the PR is `{ from: "L", to: "P", label: "Done · Open PR", status: "completed" }`. Use one row per message, with `planned` and `unverified` for the gray cases. Each message gets its own copy of the arrowhead. On a light background, use a white text halo where lifelines cross labels. For the pinned preview, scope `paint-order: stroke fill; stroke: white; stroke-width: 4px; stroke-linejoin: round` to `.messageText`, `.loopText` and `.loopText > tspan` on white. The label fill still matches its message and tip. At narrow widths, preserve readable type using a diagram-local scroll region with visible scroll guidance and keyboard access.

## Share and verify

Default to compact Markdown with fenced Mermaid blocks. For a destination without Mermaid rendering, deliver the Mermaid source with a rendered diagram or readable text sequence. For requested HTML, include the diagrams and a readable text fallback. In diagrams-only mode, attach any text fallback to its corresponding diagram.

Before delivery, compare the diagrams with the Activity mapping and sources. Check dependency direction, actual owners, lane order and groups, statuses, branch conditions, and fragment boundaries. Render the actual output at desktop and narrow viewport widths. Inspect participant icons, box and loop extents, clipping, unintended line and label overlaps, contrast, and legibility. At narrow widths, check any scrolling or navigation and verify that the last lane is reachable. In a colored render, check the line, label and arrowhead for completed, planned and unverified messages, including differently colored messages that originally shared a marker.

Record the renderer and browser versions, environment, viewport dimensions, limitations and a rerunnable command or preview entry point. Use temporary private material for verification evidence within the authorized scope. Report unavailable checks and unresolved facts as unverified. In diagrams-only output, place any visible limitations in the applicable diagram or its legend or note.

Keep reusable examples fictional. For shared output, include only details approved for the audience and use stable aliases to preserve relationships when redacting identifiers. Exclude credentials and raw CLI payloads. Check prose, diagrams, links and embedded HTML data for private names, URLs and local paths before delivery. Write only the requested overview artifact. Route changes belong to [lb-plan](../lb-plan/SKILL.md) and ordinary progress queries to [lb-status](../lb-status/SKILL.md).
