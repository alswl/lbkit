# Present one diagram per Stage

Use [present.py](../scripts/present.py) on a reviewed overview mapping. The
entry point presents supplied data. Build the mapping from the authorized
Logbook, route and evidence using the Skill workflow before invoking it.
Keep the mapping and output in an approved scratch directory.

## Mapping

Use UTF-8 JSON with this structure. Include one Stage entry per route
Stage, in route order. Keep the complete Stage graph in one unfenced
`mermaid` string. Include each direct prerequisite as
`prerequisite → dependent` in `dependencies` and trace it in the diagram.
If a prerequisite lies outside the diagram, identify its Stage.
Use approved source locators in the same graph or legend and in `evidence`.
Start visible activity labels with the exact `ID ·` prefix. Give an
evidence-only activity a keyed note. Include all activity rows in diagram
order, with unique IDs across the overview. Use a location or role in
`lane` where an endpoint is unknown, and record the uncertainty.

```json
{
  "title": "Example handoff",
  "lang": "en",
  "summary": "The packet is ready for review.",
  "stages": [
    {
      "title": "Stage 01 Prepare",
      "mermaid": "flowchart LR\n  A[\"A01 · Done · Prepare packet\"] --> B[\"A02 · Planned · Check packet\"]\n  A -.- EA[\"A01 · Record D01 · Intake\"]\n  B -.- EB[\"A02 · Plan D02 · Review board\"]",
      "dependencies": ["T01 → T02"],
      "activities": [
        {"id":"A01","task":"T01","status":"Done","lane":"amber-kite","action":"Prepare packet","evidence":"Record D01 · Intake"},
        {"id":"A02","task":"T02","status":"Planned","lane":"Reviewer","action":"Check packet","evidence":"Plan D02 · Review board"}
      ]
    }
  ]
}
```

`summary` is optional. The full view includes it. For diagrams only use
`--mode diagrams` before the view name. It keeps the Stage diagrams, their
controls and evidence, and omits the full-view summary. Markdown destinations
continue to use fenced Mermaid directly.

## Controlled HTML

Use an approved local Mermaid bundle. The preview was checked with
`mermaid@11.12.0`. When the approved runtime is missing and installation is
authorized, prepare that pinned version inside the approved scratch directory.

```sh
npm install --registry https://registry.npmjs.org --cache "$SCRATCH/npm-cache" \
  --prefix "$SCRATCH/runtime" --ignore-scripts --no-save --package-lock=false mermaid@11.12.0
python3 "$OVERVIEW_DIR/scripts/present.py" "$SCRATCH/overview.json" --mode diagrams html \
  --mermaid "$SCRATCH/runtime/node_modules/mermaid/dist/mermaid.min.js" \
  --output "$SCRATCH/overview.html"
```

Open the HTML in the local browser with access to the same bundle path.
The preview initializes Mermaid in strict mode. A diagram that fails to
render opens that Stage's text view. Starts are fitted independently and
never enlarged by fit. On a narrow view use fit to see the whole structure,
then use actual size or the text view to read long labels. Width switching
applies to the page. Fit and actual size apply to each diagram. The activity
buttons highlight and focus the corresponding diagram label at actual size,
or focus its readable evidence record when a label cannot be found.
Check the locator against the intended node, message or note and its lane.

## Terminal

```sh
python3 "$OVERVIEW_DIR/scripts/present.py" "$SCRATCH/overview.json" terminal --width 44
python3 "$OVERVIEW_DIR/scripts/present.py" "$SCRATCH/overview.json" terminal --activity A02 --width 44
python3 "$OVERVIEW_DIR/scripts/present.py" "$SCRATCH/overview.json" terminal --stage 1 --wide | less -S
```

The default width follows the terminal. The wrapped text diagram keeps
activity IDs, visible statuses, actors, actions and evidence together.
Use `--stage` to select a Stage by its one-based route position,
`--activity` to look up an ID, or search the same ID in the pager.
In wide mode use the pager's horizontal scrolling. Compare both views
against the source before delivery and report any host limitations.
