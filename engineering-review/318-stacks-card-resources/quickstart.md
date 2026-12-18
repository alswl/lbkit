# Verify Stacks card resources

Use independent verification with a pinned candidate revision and a separate
baseline checkout. Record both CLI build identities. Seed a new consumer with
the two public [Cedar and Pine cards](../012-stacks-metadata/quickstart.md#install-and-seed).
Run the baseline and candidate on the original bytes and archive the command,
stdout, stderr, exit code and generated SHA-256 digests in verification storage.
See the [design matrix](design.md#验证计划) for expected compatibility.

For Pine, append this body. Each line within the list is an explicit resource.
Use a fictional absolute file URI for the syntax-only case.

```markdown
<!-- lb-stack:resources -->

- docs: [Handbook][handbook]
- docs: [Runbook](http://docs.example.org/runbook)
- skill: Review delivery — `example/review`
- docs: [Local copy](file:///example/opaque.pdf)

[handbook]: https://docs.example.org/relay
```

Run `lb stack resources pine-relay --json`, `lb stack find wood --json`,
`lb stack check --json`, `lb stack build --json`, and repeat check and build.
Expect Handbook once, plus Runbook and the Skill, with the original score and
ready status. The local URI must stay absent from query and index bytes. Then
test body-only by removing YAML resources, conflict by changing the Handbook
label, and unsafe paths by using parent traversal and a symlink into a
repository directory. The bad variants must return the contracted diagnostic,
without a partial result or writes. Restore exact original card bytes and
rebuild with the pinned baseline to check recovery.

In an approved installed Skill session, read the candidate card and report
which resource can be queried and which is syntax-only. With explicit write
authorization and a fictional observed result, apply one uses update for the
registered main Logbook. Preserve the exact body and unrelated front matter.
Run build and check, then repeat the same operation and verify there is still
one use for the card/log pair and no generated changes. Store original traces
outside the product repository.
