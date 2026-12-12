# Preview a self-check declaration

Run these blocks in the same shell, starting in an empty scratch directory
with `lb` and `jq` on `PATH`. The Task, actor and decisions below are fictional.
Use the current reviewed references and actual sourced decisions for a real Task.

```sh
cat > log.md <<'EOF'
# Catalog example

## Stage 01 Review

- [ ] Review catalog
EOF
printf '# Catalog example notes\n' > thinking.md

lb log init-state log.md --name catalog --document thinking.md --json > run.json
lb task identify log.md --stage 'Stage 01 Review' --task 'Review catalog' \
  --task-id task-catalog --json
lb log sync-state log.md --json
lb log route log.md --json > route.json
run_ref=$(jq -er '.state.identity.run_id' run.json)
scope_ref=$(jq -er '.task_scopes["task-catalog"]' route.json)

jq -n --arg scope "$scope_ref" '{
  actor: "sailor-example",
  scope_ref: $scope,
  candidate_ref: "catalog-v1",
  checks: [{check_id: "catalog-format", subject_id: null}]
}' > plan.json
```

Record a sourced Task confirmation and two active grants. Both grants cover
the same Task and actor, with different approved check lists.

```sh
jq -n --arg run "$run_ref" --slurpfile plan plan.json '
  $plan[0] as $plan |
  {scope: "task-catalog", route_ref: $plan.scope_ref} as $scope |
  ($scope + {
    id: "grant-example-a", task_id: "task-catalog", actor: $plan.actor,
    action: "preflight-plan", status: "granted", candidate_ref: $plan.candidate_ref,
    source: "Example decision A", checks: $plan.checks
  }) as $grant |
  {
    run_ref: $run,
    confirmations: [$scope + {status: "confirmed", source: "Example route review"}],
    observations: [],
    grants: [$grant, ($grant + {
      id: "grant-example-b", source: "Example decision B",
      checks: [{check_id: "catalog-links", subject_id: null}]
    })]
  }
' > readiness.json

record_example() {
  lb log record-readiness log.md --thinking thinking.md --input-file "$1" --dry-run --json &&
  lb log record-readiness log.md --thinking thinking.md --input-file "$1" --json &&
  lb log sync-state thinking.md --json
}
record_example readiness.json

preview_example() {
  token=$(lb log execution context log.md --json | jq -er '.version_token') || return
  lb log preflight-plan log.md --task-id task-catalog --input-file plan.json \
    --expect-execution-version "$token" --dry-run --json
}
preview_example
```

The final command exits 4. Its error identifies `grant-example-a` and
`grant-example-b` and shows their respective `checks` values.

Suppose the authority confirms decision A as the applicable authorization.
Append a record that supersedes B and repeats A's approved source and fields.
Keep both original records in the submitted array so the revision is traceable.

```sh
jq '.grants += [(.grants[0] + {
  id: "grant-example-b-revised", supersedes: "grant-example-b"
})]' readiness.json > revised-readiness.json
record_example revised-readiness.json
preview_example
```

The unchanged `plan.json` now previews successfully with `Example decision A`
as the source. The preview saves no plan and starts no preparation check.
