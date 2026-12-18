# Render an overview as text

Use the same reviewed Stage diagrams and Activity keys for terminal, plain-text,
and other destinations that need text. Preserve Mermaid fences when the user
requests source or the destination renders Mermaid. Start with a separate
`.mmd` for each Stage in a temporary directory inside the approved worktree.

## Resolve the renderer

- If the host exposes a `beautiful-mermaid` Skill, read its installed
  definition and use its text-rendering entry point. A local Skill definition
  and its referenced executable establish Skill availability. npm package
  resolution establishes runtime availability. Check both independently.
- If the Skill is missing, use a host-approved public Skill distribution if
  available. Otherwise report that the Skill is unavailable and use the
  public npm runtime with lb-overview's [text renderer](../scripts/render-text.mjs).
  An npm install only prepares the runtime. Keep local Skill files out of
  shared output and product changes.

Reuse a working compatible runtime with `beautiful-mermaid@1.1.3` and
`string-width@7.2.0`. When those packages are missing, use Node.js 22.16+
and npm to install them from the public registry within the temporary directory.
Here `SCRATCH` is that directory, `OVERVIEW_DIR` is the directory containing
the loaded lb-overview Skill, and `RUNTIME` is a directory from which Node can
resolve the packages.

```sh
RUNTIME="$SCRATCH/runtime"
npm install --registry https://registry.npmjs.org --cache "$SCRATCH/npm-cache" \
  --prefix "$RUNTIME" --no-save --package-lock=false --ignore-scripts \
  beautiful-mermaid@1.1.3 string-width@7.2.0
node "$OVERVIEW_DIR/scripts/render-text.mjs" "$RUNTIME" "$SCRATCH/stage.mmd"
```

If using the installed Skill, invoke its entry point with the same runtime and
diagram. Capture stdout, stderr and exit status separately per diagram. If
Node, npm or package installation fails, report the specific gap and use the
fallback. Keep installs out of machine-wide locations and consumer manifests.

## Check and present each diagram

Use a plain-text code fence for actual renderer output. Check display-column
alignment, original Chinese labels, endpoints and arrow direction against the
source, and check each Activity key, status, dependency, group, fragment and
note against the reviewed mapping. Some Mermaid syntax can be silently dropped
even when the command succeeds. Split or shorten a diagram where needed for
readability, keeping the meaning and traceability. A renderer hint, source-only
fence or hand-drawn approximation does not establish a text render.

For a failed or lossy diagram, give its Stage a brief concrete failure reason
and a readable ordered sequence or dependency list. Carry the same Activity
keys, actors, statuses, prerequisites, group and fragment scope, evidence
locators, and entry points into that fallback. For diagrams-only, put the
fallback and legend directly under the affected Stage heading as a text block.
Keep any successful Stage in its rendered form. Retain source when requested
or when needed for a rerun. Use textual statuses throughout.
