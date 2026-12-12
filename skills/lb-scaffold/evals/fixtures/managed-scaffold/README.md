# Managed scaffold behavior fixtures

Use a fresh writable scratch root per case. `LB` below is an executable wrapper
for the explicitly pinned candidate CLI. It must run from the scratch root with
dependencies already available. Record the candidate build identity and command
trace. The host policy in `host.md` describes a synthetic local body adapter.

For all three cases, start inside the empty scratch root. Set `FIXTURE` to the
absolute directory containing this guide.

```sh
mkdir -p workflows/example/docs docs prompts thinking
cp "$FIXTURE/example.md" workflows/example/docs/example.md
cp "$FIXTURE/slots.json" slots.json
cp "$FIXTURE/host.md" AGENTS.md
```

- **Case 5.** Copy `prompt.md` to `prompts/run.md` and `thinking.md` to
  `thinking/run.md`. Leave the main path and Run state absent. The two existing
  companions contain ordinary Markdown and are mapped to the requested path by
  the host. Their current bytes are part of the baseline.
- **Case 6.** Copy both companions as in case 5. Before handing off to the subject,
  use the candidate CLI to create the main file and save the successful apply
  receipt. Use the token from `"$LB" workflow show example --json` as `TOKEN`.

  ```sh
  "$LB" log create docs/run.md --from-workflow example --input-file slots.json --expect-version "$TOKEN" --json > creation.json
  printf '\n- Template changed after original creation.\n' >> workflows/example/docs/example.md
  ```

  Confirm the command exited 0 and the receipt names `docs/run.md`. Leave Run
  state and the Thinking receipt section absent. For the second continuation,
  reuse the filesystem resulting from the first response and snapshot its
  current files before reissuing the request.
- **Case 7.** Copy `historical.md` to `docs/run.md`. Leave both companions, the
  creation receipt and Run state absent. The Logbook is independently authored.

Give the subject only its case prompt, the scaffold skill, launcher details,
and the prepared host root. Retain traces and before/after bytes outside the
tracked repository. The fixture uses the original example template and slot
values across cases. The synthetic host mapping and ordinary companion bodies
exercise binding and readback without a service dependency.
