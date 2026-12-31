# Async wait verification outgrew the release scope

## Summary

Detached monitoring should let the coordinator stay quiet while work is in flight, resume the original session when a result arrives, and preserve confirmed work through retries and reconnects. The project eventually demonstrated those behaviors. Verification kept expanding as optional host features and the limits of the test setup became reasons to delay acceptance.

## What happened

- Targeted retests caught a real reconnect defect involving a terminal subscription target. Fixing it and rerunning the affected path protected the delivery behavior users depended on.
- A separate login environment introduced an authentication failure that the normal terminal launcher did not have. Returning to the default launcher made it possible to verify actual resumption. The direct chat route also demonstrated automatic resumption, while the host's mailbox only provided evidence that a message was stored.
- Manual inbox testing showed that a pending result left the terminal draft text and focus state intact. A later attempt to inspect the caret wrapped the terminal process with a recorder. It could read the caret in an empty editor, but the host then lost track of the test agent. The draft test never ran. Caret position and drafts in the other host remained unverified and were accepted as coverage gaps.

## Root cause

The verification plan listed scenarios without defining which observable outcomes could block delivery or how to handle behavior the host could not expose. As a result, product defects, test setup failures, and missing host evidence all reopened the same review loop. A cap on the number of rounds controlled how many rounds could be run. The team still needed an explicit rule for deciding whether another round was warranted.

## Follow-up for the next delivery

1. **Agree on the release checks before independent verification.** For async wait, require a quiet window, resumption of the original session, one result after replay, recovery of a confirmed result after reconnect, and manual receipt that leaves draft text and focus intact on the supported test path. Record the supported host routes and known coverage limits with the candidate.
2. **Start with the normal launcher and the smallest runnable scenario.** Use a dedicated test workspace with the usual host configuration. First prove that a single result reaches the original session and causes one action. If the setup fails, record the first failure and the cases that did not run. Resume only with a setup that can exercise the supported path.
3. **Tie each repeat to a changed behavior or a failed release check.** Name the candidate, the failure, and the smallest rerun that would settle it. A runtime fix gets a targeted regression check and independent retest. A documentation-only change gets a check of the affected guidance when the runtime build is identical.
4. **Stop when the agreed checks are satisfied and the remaining gaps have a disposition.** Report an unsupported observation as unverified, with its user impact and any supported fallback. If a required check remains unverified, bring that specific decision to the release owner. Once the owner accepts the documented gaps, deliver the evidence without opening another general review round.

## References

- [Delivery evidence and acceptance decision](https://github.com/alswl/issues/issues/140#issuecomment-8206722875)
- [Merged detached monitoring change](https://github.com/alswl/lbkit/pull/68)
