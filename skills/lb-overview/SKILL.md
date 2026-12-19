---
name: lb-overview
version: 0.6.1-dev
description: "Map a Logbook into one diagram per Stage for handoff, release or acceptance review. Deliver each requested target as native Mermaid, controlled HTML, terminal diagram rendering or terminal activity lookup. Report the actual renderer and runtime outcome, or explain why an activity-only lookup did not invoke a renderer. Use lb-status for progress and lb-plan for route changes."
---

# Map the delivery route

## Read the route and map the Activities

Follow the consuming repository's root `AGENTS.md` and the [document read workflow](../lb-update/references/document-adapters.md#cli-invocation-in-this-repository) to resolve the target and launcher. Resolve `LOG_MARKDOWN_PATH` to the current Logbook Markdown file path as seen from the approved root. Before each invocation, check that the path names that file in the invocation root. A Run ID or Run name is invalid here. Cross-check the file contents, `bin/lb log route "$LOG_MARKDOWN_PATH" --json`, and `bin/lb log context "$LOG_MARKDOWN_PATH" --no-link-content --json`. Use the route for Stage order, direct dependencies and `route_ref`. Compare it with the Markdown and context for current Task state, recorded roles and actual owners. If the context flag is unavailable, use the route and Markdown and state which facts the restricted read could establish. Keep the fallback read-only and skip default context and other commands that might read linked target bytes.

Read relevant authorized Thinking and result records for candidates, entry points, gates and handoff evidence. Use evidence only for the action, candidate and environment it covers. Label historical evidence and proposals where they affect a handoff. For conflicting or missing sources, state what could not be reconciled or checked and keep the affected fact unverified. Resolve dependency direction against the direct prerequisites before drawing.

Use `bin/lb task list --with-execution --group-execution --json` for an
execution overview across projects. Pass `"$LOG_MARKDOWN_PATH"` for one
Logbook. Use the returned `tasks`, `groups` and `attention` together, with group
and attention indexes referring to the same deduplicated task list. Show the
executor alongside the machine evidence, bound directory and verification
time. A relative `local` or saved profile label does not identify a physical
host. Highlight active Tasks without a recorded start, unreadable rows and
unknown machines. Preserve repository and assignee when the executor is
unknown. An empty shell or submitted message supplies no start evidence.
If the option is unavailable, mark execution attribution as unverified.

Before drawing, make a reviewable mapping with one row and a unique, stable key per Activity. Record its Stage, initiator, recipient, action or deliverable, status, source locator and known Skill, CLI or platform entry point. Separate PR events, automated checks and human acceptance even when a single Task records them. Assess outcome and actor evidence independently for each row. Mark an Activity completed only with applicable evidence. Mark a known future action as planned and an asserted outcome without settled evidence as unverified. Attach planned tools to the planned actions they support and cite execution evidence for any claimed use.

## Choose the requested output

- **Full overview.** Include a summary of the delivery goal, current breakpoint or recorded outcome, and next handoff condition. Include a Stage table in route order with the responsible repository or role, deliverable and exit condition. Under each Stage, include the Activity mappings using the same keys as the diagram. Omit a duplicate Activity table when the diagram provides the complete mapping and evidence. At human gates include the review input, applicable candidate or environment, and clearance condition. When Task detail is requested, include Task IDs, recorded owners, direct prerequisites and current states under their Stages. Keep unresolved facts visible.
- **Diagrams only.** Use one page H1 and one H2 with its corresponding diagram for every route Stage, in route order. Use only the Stage headings at H2. Put the Activity key on every Activity arrow and resolve it within the same diagram in an adjacent note or a keyed legend. Give each key an approved source locator and the known Skill, CLI or platform entry point. Mark missing source or tool details as unverified. Put shared explanations and Stage-specific dependencies, conditions, evidence gaps and render limitations in the corresponding diagram notes or legend. This mapping must be visible within the diagram without a separate table, heading or paragraph.
- **Mermaid in either mode.** In both full and diagrams-only output, create exactly one diagram per Stage in route order. Use a `flowchart` for a simple Stage and a `sequenceDiagram` for a Stage with cross-repository handoffs. Keep long handoffs in their own Stage diagram. Draw direct dependency arrows from prerequisite to dependent where both endpoints appear. Name an out-of-diagram prerequisite in the dependent Stage's diagram.

## Present the reviewed diagrams

Prepare one shared mapping from the reviewed route, activities and Mermaid
sources. Keep Activity IDs stable across each diagram, evidence, fallback and
locator. Start labels with the Activity ID followed by ` · ` so the HTML
preview can find the actual message or node. Include direct dependencies,
actors, actions, visible status, evidence and the human gate in the text view.

Identify what the user asked for at each destination. An HTML diagram request
does not turn a terminal activity-only lookup into a terminal diagram request.

- **Native Mermaid or source requested.** Deliver the Stage diagrams as
  Mermaid fences.
- **Controlled HTML requested.** Use the [Stage presentation workflow](references/stage-presentation.md)
  for independent fit and actual size, width controls, keyboard panning,
  and Activity lookup. Keep a readable Stage fallback in the page.
- **Terminal diagrams or rendered text requested.** Follow the
  [text output workflow](references/text-output.md) for every requested
  Stage. Discover the installed beautiful-mermaid Skill or prepare the
  approved public npm runtime in the worktree. Verify each render against
  its source. Use the Stage presenter for readable fallback where rendering
  fails or loses information. Keep each successful diagram as rendered.
- **Terminal activity lookup requested.** Use the
  [Stage presenter](references/stage-presentation.md#terminal) with
  `--activity` and the requested width. When the terminal request only asks
  for a lookup, deliver the matching record in activity lookup mode. State
  explicitly that the renderer was not run because the terminal request was
  for activity lookup only.
- **Terminal diagrams and lookup both requested.** Run both paths using the
  same mapping and deliver both results. A width constraint, Activity ID or
  completed HTML preview does not replace a requested terminal diagram.

Report each requested target's actual tool outcome in the final response.
For rendered text, report Skill discovery, runtime reuse or installation, and
each Stage's result or fallback. For terminal lookup, report the locator,
selected ID and width. Describe an unrun step as unrun. Report installations
only when they occurred.

## Draw Stage sequences

- Declare the participating lanes explicitly in left-to-right order: Admiral, Captain, Sailors, then platforms. Choose the icon from the recorded participant type, independent of the role title. Use Mermaid `actor` for a person, a robot icon for an Agent (for example, a robot glyph in a `participant` alias), and a plain `participant` rectangle for a platform. For an Agent assigned by repository, the entire label text, excluding the icon, is the bare repository name. Use `participant L as 🤖 amber-kite` for the Agent assigned to `amber-kite`. Omit person names, role titles and separators from repository-assigned Agent labels. For other lanes, use the recorded direct role, person's name or platform name. A recorded Agent Captain uses a robot, for example `participant C as 🤖 Captain`. With no recorded type, put the role and type uncertainty in a short note and defer the lane. Repositories and environments have no separate lanes. Use a native Mermaid `box` for multiple participants in the same role group and leave singleton groups unboxed.
- Draw one message for each mapped Activity with established endpoints. Label the message with its key, action or deliverable, and readable status. In the message or its keyed annotation, attach the relevant verified or planned entry point. A verified Activity with established initiator and recipient gets its own completed message, even when a sibling Activity for the same Task lacks evidence. For a recorded outcome with unknown initiator or recipient, show the evidence and the unknown endpoint in a keyed note and omit the arrow for that Activity. Show deployment to an environment, publication, observation and verification as actions.
- For opening a PR, merging it, or creating or publishing a tag on a platform, draw each distinct platform action from the person or Agent established by the evidence to the platform that actually handles it. Use a keyed note for a local Git tag action, including the recorded owner, tool such as `git tag`, and evidence. Omit self-messages for these actions and keep local commands and environments out of platform lanes. If the source establishes only a local tag, leaves the platform unknown, or merely implies publication, use a keyed note that states the verified fact and remaining uncertainty. When local creation and platform publication are both evidenced, retain separate keyed records and draw the publication arrow from its evidenced publisher to the actual platform.
- Use native `loop` blocks for per-PR work and phased rollout batches where the route supports them. Include only Activities that repeat per PR or batch. Put one-time release-wide tagging and closeout after the relevant loop. Use `alt` for evidenced alternatives, `opt` for evidenced optional actions, and `break` for a recorded stop or abort condition. Put the optional action messages themselves inside their `opt`, including the request and approval when both are optional. Keep the same actions out of sibling branches and avoid notes-only optional fragments. A trigger that is only a prerequisite belongs in the fragment label or Activity annotation. Preserve scope and status when a repeated Activity has mixed outcomes. Show a verified instance and the pending or unverified remainder separately when necessary.
- Apply status color to each Activity's message line, arrowhead and label together. Use green for evidence-confirmed completion and gray for planned or unverified work. Retain textual statuses for accessibility and for hosts that render standard Mermaid with their own palette. Use color that contrasts with the actual diagram background. Lane and fragment styling identify structure independently of Activity status.

## Render Activity colors

Standard Mermaid sequence syntax has no portable per-message color setting. Use an approved, controlled renderer to deliver the colored view. In ordinary Mermaid hosts keep the message statuses in text and put the actual rendering limit in the diagram note or legend, for example, "Status shown in text. This host does not apply per-message colors." If supported by the destination and requested format, provide the approved colored rendering alongside the Mermaid source.

The following fictional example uses Mermaid 12.3.0 with the classic look, default theme, and plain, unique, single-line message labels. The fictional record identifies the Admiral as a person and the Captain as an Agent. The keyed notes show the traceability required in diagrams-only mode. Match the rendered message against the Activity's exact label and endpoints before coloring. Keep the notes and native fragment boxes outside the SVG message mapping.

```mermaid
sequenceDiagram
    actor A as Admiral
    participant C as 🤖 Captain
    box Sailors
        participant L as 🤖 amber-kite
        participant M as 🤖 velvet-fern
    end
    participant P as Cedar Forge
    Note over C,P: F12 Forge PR J3 merged event · Forge PRs<br/>Merge recorded, initiator unknown
    loop For each PR
        L->>P: F01 Done · Open PR
        P->>L: F02 Done · Report check result
        M->>P: F03 Unverified · Submit review
        alt Review ready for acceptance
            A->>C: F04 Done · Accept candidate
            C->>P: F05 Done · Merge PR
        else Changes requested
            M->>L: F06 Planned · Return review notes
        end
    end
    Note over C: F13 Done · Captain created tag locally<br/>Release log T8.1 · git tag
    C->>P: F07 Done · Publish release tag
    loop For each rollout batch
        L->>P: F08 Planned · Deploy batch
        opt Low-traffic window
            M->>C: F09 Planned · Request extended metrics
            C->>M: F10 Planned · Approve extended metrics
        end
        break Error budget exceeded
            C->>P: F11 Planned · Halt rollout
        end
    end
    Note over A,P: F01 Forge PR K8 opened event · Forge PRs<br/>F02 Forge check K8 result · Forge Checks<br/>F03 Review R8 submission report · Forge Reviews, receipt unverified<br/>F04 Decision D8 acceptance · Review board<br/>F05 Forge PR K8 merged event by Captain · Forge PRs<br/>F06 Review plan section Revisions · Forge Reviews (planned)
    Note over A,P: F07 Forge tag T8 pushed by Captain · Forge Tags<br/>F08 Rollout plan section Batches · Forge Deployments (planned)<br/>F09 Rollout plan section Metrics request · Review board (planned)<br/>F10 Rollout plan section Metrics approval · Review board (planned)<br/>F11 Rollout plan section Stop rules · Forge Deployments (planned)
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

For example, the row for opening the PR is `{ from: "L", to: "P", label: "F01 Done · Open PR", status: "completed" }`. Use one row per message, with `planned` and `unverified` for the gray cases. Each message gets its own copy of the arrowhead. On a light background, use a white text halo where lifelines cross labels. For the pinned preview, scope `paint-order: stroke fill; stroke: white; stroke-width: 4px; stroke-linejoin: round` to `.messageText`, `.loopText` and `.loopText > tspan` on white. The label fill still matches its message and tip.

The controlled preview supplies a focusable scroll container for each diagram.
Check fit and actual size independently for each Stage and use the Activity
locator to verify the visible ID and intended lane or evidence note.

## Share and verify

Default to compact Markdown with fenced Mermaid blocks. For requested HTML, include the diagrams and readable text fallback. For terminal diagram requests, deliver each verified text render or its readable Stage fallback. For terminal activity lookup, deliver the requested record from the same mapping. In diagrams-only mode, attach each fallback to its corresponding Stage.

Before delivery, compare the diagrams with the Activity mapping and sources. Check dependency direction, actual owners, lane order and groups, statuses, branch conditions, and fragment boundaries. Check each lane against its recorded type and label, including that each repository-assigned Agent label is exactly its repository name after removing the icon. Trace every Activity arrow by key to its source and tool in the diagram or full overview table. For browser-rendered output, render the actual output at desktop and narrow viewport widths. Inspect participant icons, box and loop extents, clipping, unintended line and label overlaps, contrast, and legibility. At narrow widths, tab to the scroll region, confirm visible focus, and use real ArrowRight and ArrowLeft key presses to measure changes in its scroll offset and reach the last lane. Setting the offset directly verifies geometry only. Report untested keyboard behavior as unverified. In a colored render, check the line, label and arrowhead for completed, planned and unverified messages, including differently colored messages that originally shared a marker.

Record the renderer and browser versions, environment, viewport dimensions, limitations and a rerunnable command or preview entry point. Use temporary private material for verification evidence within the authorized scope. Report unavailable checks and unresolved facts as unverified. In diagrams-only output, place any visible limitations in the applicable diagram or its legend or note.

Keep reusable examples fictional. For shared output, include only details approved for the audience and use stable aliases to preserve relationships when redacting identifiers. Exclude credentials and raw CLI payloads. Check prose, diagrams, links and embedded HTML data for private names, URLs and local paths before delivery. Write only the requested overview artifact. Route changes belong to [lb-plan](../lb-plan/SKILL.md) and ordinary progress queries to [lb-status](../lb-status/SKILL.md).
