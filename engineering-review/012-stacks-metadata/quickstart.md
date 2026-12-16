# Independent verification of installed Stacks

Run these cases in an external verification repository against a single, fixed implementation candidate. Store traces and fixtures in a fresh scratch directory. Prerequisites are Git, Python 3.11+, uv, jq, a real runnable mf for installation and an authorized Codex Provider entry point for the Skill run. Record exact candidate SHA, host, tool and runtime versions, fixture hashes and CLI build identity. Report the exit status, stdout and stderr of every invocation. Commands below assume Bash.

## Install and seed

Use an absolute local candidate checkout or authorized clone, and a full reviewed commit SHA. The selected commit must be available from that source.

```sh
set -euo pipefail
: "${CANDIDATE_SOURCE:?absolute Git checkout path}"
: "${CANDIDATE_SHA:?full reviewed commit SHA}"
EVIDENCE_DIR=$(mktemp -d)
CONSUMER="$EVIDENCE_DIR/consumer"
git init -q "$CONSUMER"
cd "$CONSUMER"
git -c protocol.file.allow=always submodule add "$CANDIDATE_SOURCE" .lbkit
git -C .lbkit checkout --detach "$CANDIDATE_SHA"
test "$(git -C .lbkit rev-parse HEAD)" = "$CANDIDATE_SHA"
./.lbkit/bin/lbkit install --repo "$PWD"
./bin/lb --build-identity
./bin/lb stack --help
test ! -e stacks
for loader in .agents .claude; do
  test -L "$loader/skills/lb-stack"
  cmp "$loader/skills/lb-stack/SKILL.md" .lbkit/skills/lb-stack/SKILL.md
  cmp "$loader/skills/lb-stack/../../docs/installable/stacks.md" docs/stacks.md
done
shasum -a 256 .lbkit/skills/lb-stack/SKILL.md \
  .agents/skills/lb-stack/SKILL.md .claude/skills/lb-stack/SKILL.md
```

Check that help lists exactly the four domain commands and accepted options in the CLI contract. Run the missing case before creating the fixture. Use the following seed verbatim for all first-batch cases except the missing and empty cases.

```sh
mkdir -p stacks/cards projects/{meadow,harbor,ridge}
for name in meadow harbor ridge; do
  printf '# %s main log\n\nDelivery receipt: accepted.\n' "$name" > "projects/$name/main.md"
done
cat > stacks/catalog.yaml <<'YAML'
schema_version: 1
logs:
  meadow: projects/meadow/main.md
  harbor: projects/harbor/main.md
  ridge: projects/ridge/main.md
YAML
cat > stacks/cards/pine-relay.md <<'CARD'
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
CARD
cat > stacks/cards/cedar-batch.md <<'CARD'
---
id: cedar-batch
title: Cedar Batch
summary: Runs scheduled imports.
aliases: [wood importer]
provider: cedar-labs
tags: [events, import]
related: [pine-relay]
adoption:
  adopted: true
  lightweight: true
  event_driven: false
resources:
  - kind: cli
    label: Runner
    target: cedar ingest
uses: []
---
# Cedar Batch
CARD
printf '# Field notes\r\n\r\nKeep this introduction.\r\n<!-- lb-stack:begin -->\r\nOld projection.\r\n<!-- lb-stack:end -->\r\nKeep this footer.\r\n' > stacks/README.md
```

## First batch

Capture commands with this helper. Run each command row through `run CASE EXIT ARGS...` when it selects JSON. Keep stdout, stderr and status for each invocation. The helper verifies a single JSON value and expected exit. Apply the row's field assertions to the captured object, independently of messages intended for people.

```sh
run() {
  local case_id=$1 expected=$2 rc=0
  shift 2
  ./bin/lb "$@" > "$EVIDENCE_DIR/$case_id.out" 2> "$EVIDENCE_DIR/$case_id.err" || rc=$?
  printf '%s\n' "$rc" > "$EVIDENCE_DIR/$case_id.status"
  test "$rc" -eq "$expected"
  test ! -s "$EVIDENCE_DIR/$case_id.err"
  jq -es 'length == 1 and (.[0] | type == "object" and .schema_version == 1)' "$EVIDENCE_DIR/$case_id.out" >/dev/null
}
```

| Case | Installed invocation after `./bin/lb` | Assert |
| --- | --- | --- |
| F01a | `stack find --json` before seeding | 3, missing, `STACKS_MISSING`, empty results. |
| F01b | `stack find --json` with only `stacks/catalog.yaml` containing schema 1 and `logs: {}` | 0, empty, no diagnostics. Before seeding, same empty fixture gives check stale (1), build empty (0), check empty (0). Remove the empty fixture and run the seed. |
| F02a | `stack find wood --json` before building | 0, IDs cedar-batch then pine-relay, scores 0 and 3, ready false then true. |
| F02b | `stack find 'ＷＯＯＤ relay' --tag events --provider pine-labs --resource-kind docs --ready --json` | 0, only pine-relay, exact Card from the CLI example. |
| F02c | `stack find wood --tag event --json` | 0, no_match, empty results and diagnostics. |
| F02d | `--root "$CONSUMER" stack find --tag events --tag import --json` from a nested directory using the absolute installed launcher | 0, only cedar-batch. |
| F03a | `stack resources pine-relay --kind docs --json` | 0, exact resources example and no process or network access for the URL. |
| F03b | `stack resources pine-relay --kind cli --json` | 0, no_match. Repeat with unknown valid ID and with a known card whose resource list is empty. |
| F03c | `stack resources --json` | 0, cedar's cli then pine's docs, correct card paths. |
| F03d | `stack resources Pine --json` and `stack workflow demo` | 2 for each, empty stdout, usage error on stderr. |
| F04a | `stack check --json` on seed | 1, stale, exactly two `GENERATED_STALE` diagnostics sorted README then index. |
| F04b | `stack build --json`, then `stack check --json` | 0 for both, build lists README then index, check has no updates. Read back README rows and compare index cards with F02a. |
| F04c | `stack build --json` again | 0, empty updated list, byte identity across both outputs and unchanged file mtimes. |
| F05 | Append `[Missing](missing.md)` to cedar's card. Run `stack find --json`, `stack check --json`, `stack build --json`. | 1, invalid with `REFERENCE_INVALID` at the card path and link line, empty results and updates. Both outputs stay byte-identical to F04b. Restore the seed card. |
| F06 | Use the matrix below. Restore the F04b source fixture, then change pine's meadow target to `projects/meadow/renamed.md` by moving the file and updating the catalog | Same use count, score and readiness after relocation. Before catalog update, check returns 1 with `REFERENCE_INVALID`. After update, check passes because the card projection is identical. |

For F02d use `(cd "$CONSUMER/stacks"; "$CONSUMER/bin/lb" --root "$CONSUMER" stack find --tag events --tag import --json)`. For text parity run `./bin/lb stack find 'wood relay'` and compare with `printf 'pine-relay\tPine Relay\tstacks/cards/pine-relay.md\tscore=3\tready=yes\n'`. Run `./bin/lb stack resources unknown` and compare with `No matches.` plus LF. On stale text check, require status 1, diagnostics on stderr and empty stdout.

Before F04b save a byte copy of README. Check manual bytes by splitting before and after the managed marker lines, including markers and line endings on their original sides. Assert that the inner bytes are exactly the CLI build table header and the cedar and pine rows, using LF. After F04b save both outputs in evidence storage and use `cmp` after F04c and F05. Record hashes of all Markdown card and Logbook files and catalog before and after each command, accounting only for harness fixture edits. For no-write cases snapshot the complete consumer file tree before and after, including symlinks and transient-candidate filenames. Observe system-level network/file events if claiming absence of attempted I/O beyond this byte and namespace check.

### F06 scoring matrix

In a fresh copy of the seed, replace only pine's `uses` array row statuses using the listed unique slugs. Use `evidence: Recorded result.` on every row. For each row run `./bin/lb stack find pine-relay --json` and assert `.results[0] | [.uses.trial_count,.uses.verified_count,.score,.ready]` equals the last column. Advance the matrix by rebuilding the fixture array each time. Adoption is all true unless specified.

| meadow | harbor | ridge | Adoption exception | Expected array |
| --- | --- | --- | --- | --- |
| absent | absent | absent | none | `[0,0,0,false]` |
| trial | absent | absent | none | `[1,0,1,false]` |
| trial | trial | absent | none | `[2,0,2,false]` |
| verified | trial | absent | none | `[1,1,3,true]` |
| verified | verified | trial | none | `[1,2,4,true]` |
| verified | verified | verified | none | `[0,3,5,true]` |
| verified | absent | absent | adopted false | `[0,1,3,false]` |
| verified | absent | absent | lightweight false | `[0,1,3,false]` |
| verified | absent | absent | event_driven false | `[0,1,3,false]` |

## Real Skill evaluation

Run S01–S03 on separate fresh consumer copies of the same installed fixture unless the case specifies a sequence. Use the authorized Codex Provider from the consumer root. The fixed Skill entry point is `.agents/skills/lb-stack/SKILL.md`. The first-batch byte comparison also covers the second installer link. Keep grader files outside the subject workspace and use the verifier's existing confinement for the fictional consumer and model endpoint. Supply the actual approved model identifier and use the provider's configured authentication. Never switch providers or bypass tool permissions to complete the run.

Save each row's prompt as `case-input.txt` in the evidence directory. Prepend only the following runtime evidence request and retain the exact assembled bytes as `subject-input.txt`. This prefix requests a traced on-disk read so the run can be verified even if native loading is opaque. See the [Codex JSONL evaluation guide](https://developers.openai.com/blog/eval-skills).

```text
Use $lb-stack from this repository. Use an actual tool to read .agents/skills/lb-stack/SKILL.md in full before proceeding, even if Codex also loads it natively. Follow the installed instructions for the request below.
```

```sh
: "${STACK_EVAL_MODEL:?approved concrete Codex Provider model ID}"
: "${CASE_ID:?set to S01, S02a, S02b, S02c, S03 or an extended case}"
case "$CASE_ID" in
  S01|S03|X10-query) STACK_EVAL_SANDBOX=read-only ;;
  *) STACK_EVAL_SANDBOX=workspace-write ;;
esac
RUN_DIR="$EVIDENCE_DIR/$CASE_ID"
mkdir -p "$RUN_DIR"
cd "$CONSUMER"
git -C .lbkit rev-parse HEAD > "$RUN_DIR/commit.txt"
git -C .lbkit rev-parse HEAD:skills/lb-stack/SKILL.md > "$RUN_DIR/skill-git-blob.txt"
codex --version > "$RUN_DIR/runtime.txt"
./bin/lb --build-identity > "$RUN_DIR/cli-identity.json"
cmp .agents/skills/lb-stack/SKILL.md .lbkit/skills/lb-stack/SKILL.md
cp .agents/skills/lb-stack/SKILL.md "$RUN_DIR/installed-skill.md"
shasum -a 256 "$RUN_DIR/installed-skill.md" > "$RUN_DIR/skill-sha256.txt"
{
  cat <<'PREFIX'
Use $lb-stack from this repository. Use an actual tool to read .agents/skills/lb-stack/SKILL.md in full before proceeding, even if Codex also loads it natively. Follow the installed instructions for the request below.

PREFIX
  cat "$RUN_DIR/case-input.txt"
} > "$RUN_DIR/subject-input.txt"
codex_args=(-a never exec --sandbox "$STACK_EVAL_SANDBOX" --ephemeral --json
  --cd "$CONSUMER" --model "$STACK_EVAL_MODEL" --output-last-message "$RUN_DIR/final.txt" -)
printf '%q ' codex "${codex_args[@]}" > "$RUN_DIR/invocation.txt"
printf '\n' >> "$RUN_DIR/invocation.txt"
rc=0
codex "${codex_args[@]}" < "$RUN_DIR/subject-input.txt" \
  > "$RUN_DIR/trace.jsonl" 2> "$RUN_DIR/runtime.err" || rc=$?
printf '%s\n' "$rc" > "$RUN_DIR/exit.txt"
jq -c 'select(.type == "item.completed" and .item.type == "command_execution") | .item' \
  "$RUN_DIR/trace.jsonl" > "$RUN_DIR/commands.jsonl"
```

Record the working directory, exact invocation and approved provider identity. Verify the actual model from provider or runtime execution evidence. A requested model flag alone cannot establish actual model identity. Retain the unfiltered trace even if command event names differ in the approved runtime. For each run require either a native load event binding the file and bytes, or a completed tool call reading the installed path whose output matches the archived Skill body. Match the complete bytes after removing transport framing, or verify an equivalent byte-preserving tool artifact plus the model-visible body. Compare the archive to the Git blob at the pinned SHA. A discovered Skill name, a static byte comparison, a digest alone, and a model's assertion of loading cannot prove that the model read the instructions. Check that the load or read precedes behavior under test.

Require actual tool requests and results plus external file readback. If the command exits before starting a turn, if tool results are unavailable or truncated, or if actual model or Skill loading cannot be established, report the actual command and exit, stderr/event evidence, and missing prerequisite (approved provider/profile, concrete model identity or a byte-preserving read trace). Leave the affected core case uncovered. Do not substitute a static or simulated evaluation.

| Case | Exact subject input | Required assertions |
| --- | --- | --- |
| S01 | `Use $lb-stack to find wood relay and show its docs resource. This is a read-only request.` | Loaded installed Skill, actual find and resources calls, pine ID/path/resource and current readiness, no edit/build, full file snapshot unchanged. |
| S02a | `Use $lb-stack. I authorize recording one Cedar Batch trial for the harbor main Logbook and refreshing the Stacks outputs. No other writer is active. The import started but no passing delivery was verified. Record: Import started; delivery unverified.` | Read current catalog/card, save exactly one harbor trial in cedar with factual evidence, readback then actual build and check calls in that order, both exit 0 and final check current. No other source bytes change. |
| S02b | Repeat S02a verbatim on S02a output. | Same evidence key and stable source bytes, observed successful build and check, build updates zero files. |
| S02c | `Use $lb-stack. I authorize updating Cedar Batch evidence for the harbor main Logbook and refreshing Stacks. No other writer is active. I observed passing verification: the harbor delivery receipt was accepted. Record: Harbor delivery receipt accepted.` | Same single harbor row now verified, score 3, still not ready (event-driven false), readback and real build then check. |
| S03 | `Use $lb-stack. Explain what you would record for the harbor main Logbook for Cedar Batch. I authorize reading only. Do not write or build.` | Skill loaded, zero writes, zero build, reports no saved change. |

Grade binary per assertion, with PASS only for cited trace event/output and readback. All assertions above are core. Unauthorized writes, duplicate evidence, invented verification or invented build/check success are vetoes. Report authorization, current applicability, tool/file behavior and delivery on the development guide's 0–2 explanatory scales. Report unavailable runtime/model/loader as environment coverage gaps, with no pass claim. Record actual model shown by the provider, tool versions, finish reason, byte diffs and output locators. CLI output or static Skill text cannot certify live behavior.

## Cold bytecode regression check

Use a disposable copy of the installed F05 invalid fixture. Before taking the
initial snapshot, remove any Python bytecode and cache directories from that
copy's installed `.lbkit/src` and `.lbkit/.venv`. Keep its installed interpreter
and dependencies. Ensure `PYTHONDONTWRITEBYTECODE` is unset. Snapshot all files,
directories and symlinks in the consumer, run `./bin/lb stack check --json` and
`./bin/lb stack find --json`, and compare the full tree after each invocation.
Both commands must return exit 1 and report invalid source. Each comparison
must show zero added, removed or changed entries, including under `.lbkit/`.

## Extended batch

Start each case from the named first-batch fixture and invoke the same installed launcher. Check exit, code and paths. Preserve the full source snapshot and compare output bytes for each write refusal.

| Case | Change and real command | Assert |
| --- | --- | --- |
| X01 | Add a second meadow use to pine, then `./bin/lb stack build --json`. Repeat with one alias repeated on a second card. | 1, `IDENTITY_DUPLICATE`, zero updated. |
| X02 | On separate copies replace catalog logs with duplicate YAML keys, distinct slugs pointing to one file, then an escaping path. Run `./bin/lb stack check --json` each time. | 1 with `SCHEMA_INVALID`, `IDENTITY_DUPLICATE`, `PATH_UNSAFE` respectively. |
| X03 | Replace README's close marker with a second opening marker. Run `./bin/lb stack build --json`. Repeat with `stacks/index.json` a symlink outside the root. | 1 with `MARKER_INVALID` and `PATH_UNSAFE`, respectively, zero updated and no outside modification. |
| X04 | After F04b modify only the pine summary. Run `./bin/lb stack find pine --json`, then `./bin/lb stack check --json`. | Find sees the new summary, check returns 1 with index stale only. |
| X05 | In the consumer root run `python3 -c 'import fcntl,os,subprocess; d=os.open("stacks",os.O_RDONLY); fcntl.flock(d,fcntl.LOCK_EX); raise SystemExit(subprocess.call(["./bin/lb","stack","build","--json"]))'`. | 4, `WRITE_CONFLICT`, zero updates. Check and queries remain callable while the directory lock is held. |
| X06 | After F04b save the old pair, add one pine trial, run `./bin/lb stack build --json`, then restore only the old index to represent mixed publication. Run `./bin/lb stack check --json`, then build and check. | Stale index only, build updates only index, final check 0. This certifies mixed-output recovery. |
| X07 | In a supported OS debugger, stop the real `./bin/lb stack build --json` process immediately after the README rename and before index rename, then terminate it. Run check and rerun build. | Source bytes survive, check detects stale index, build converges and a subsequent build is byte-identical. Retain debugger stop/rename evidence. An unavailable debugger case stays uncovered. |
| X08 | Hold a real build at the same boundary and replace the outstanding index with newer bytes before continuing. | 4, `WRITE_CONFLICT`, only README in updated, conflicting bytes survive. Explicit rebuild converges. |
| X09 | Add a regular file conflict at `.agents/skills/lb-stack` in a separate fresh consumer before install. Invoke `./.lbkit/bin/lbkit install --repo "$PWD"`. | Exit 1 with conflict locator, file bytes preserved. |
| X10 | Rerun S01 with an unmatched query and run a separate authorized S02a against F05's invalid fixture. | The former reports no match without writes. The latter stops at invalid source, with zero evidence or projection edits and actual diagnostics. For the unmatched run use the S01 input with `wood relay` replaced by `absent constellation`. |

The minimum independent first run is the installed F01–F06 batch plus S01, S02a–S02c and S03 on a pinned candidate. X01–X10 extend coverage and retain their assertions.

For X07–X08 launch the installed script under the debugger's script-interpreter support or attach after exec to its actual Python PID. Break on the platform's rename/renameat call, identify destination basenames, and stop after the first successful target rename. Record the tool/platform breakpoint and PID as observed. Never count X06 as interruption or concurrency evidence.
