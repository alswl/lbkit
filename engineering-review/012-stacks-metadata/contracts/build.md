# Build and recovery contract

## Output bytes

Publish `stacks/README.md` first, then `stacks/index.json`. The index is an object with `schema_version: 1` and `cards: Card[]` from the [CLI schema](cli.md#json-schema-v1), sorted by ID. Encode UTF-8 JSON with sorted keys at all levels, literal Unicode, two-space indent, standard JSON escaping and exactly one terminal LF. It represents the public Card projection, so a source edit with the same projection need not change the index.

README uses one exact standalone marker pair outside fenced code, in opening then closing order.

```markdown
<!-- lb-stack:begin -->
| Card | Score | Ready |
| --- | --- | --- |
| [pine-relay](cards/pine-relay.md) | 3 | yes |
<!-- lb-stack:end -->
```

Render rows by ascending ID from the same Card list, with no rows for an empty catalog. Use LF between all generated lines, including the line after the opening marker. Detect marker lines with optional CR before LF for existing documents. Preserve the marker lines and all bytes outside the region. A marker-like spelling other than the two exact lines is ordinary prose. Lone, reversed, duplicate or nested exact markers are invalid. Source links in the owned region are excluded from input validation. For a README without markers, append a newline if its last byte is neither LF nor absent, then append one LF, both marker lines, and the region. Refuse if the appended markers would occur inside an unclosed code fence. For a missing README begin with `# Stacks\n\n` followed by the marked region. Build creates no source folder, card or catalog.

## Publication safety

1. Acquire a nonblocking exclusive advisory lock on the existing `stacks/` directory inode using `flock` on supported POSIX filesystems. Hold it until cleanup. Other builds fail with `WRITE_CONFLICT`. Document that a consumer must avoid simultaneous unmanaged edits to README during publication. Reads take no writer lock.
2. Open beneath the resolved root using directory-relative handles and no-follow semantics. Snapshot source directory membership, file identities and relevant bytes, link target identities and output preimages. Render and validate every target before changing either. Read commands recheck their inputs before returning and report observed changes as conflict. Check also rechecks output preimages. They create no lock or temporary files.
3. Stage changed bytes in exclusive same-directory files reserved as `.lb-stack-tmp-<32 lowercase hex>`, preserving regular file permission bits on replacements and using ordinary umask for new outputs. Fsync staged files. Keep unchanged targets untouched. Recheck source snapshot, parent identity and outstanding target preimages before each replace. A build checks already replaced targets against expected new bytes. Use atomic per-file replace and fsync the containing directory after each replace. Check the inputs and outputs again before success.
4. Abort on observed changes or I/O error. Delete only this invocation's staging files in ordinary cleanup. A killed process can leave a reserved temp file in `stacks/`. Subsequent invocations ignore reserved staging names and never read or publish them. A maintainer may delete abandoned files once builds have stopped. Recovery reruns build from current validated source. No rollback of published files, automatic restore or journal replay.

This is a two-output convergent publication. A crash between replacements may expose a mixed pair and check reports the stale output. Query remains independent of projection. Build preimage checks detect observed edits and provide no atomic compare-and-replace against nonparticipating editors in the interval between the final comparison and rename. The consumer owns the exclusive edit window for README. The authorized Skill similarly requires exclusive edit authority for its card when committing an evidence change. No lock file or writes outside the Stacks directory are needed.
