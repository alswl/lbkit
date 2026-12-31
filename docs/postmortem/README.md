# lbkit Postmortems

This directory records lessons from lbkit incidents and delivery problems that can prevent repeat failures or repeated work. Use one Markdown file per incident or closely related problem, with a descriptive filename. Keep detailed trial logs and acceptance records in their original location and link to durable evidence approved for public use.

## Writing an entry

- **Summary** — describe the expected behavior and the observed impact.
- **What happened** — include the events and decisions needed to understand the outcome.
- **Root cause** — explain the conditions that allowed the problem to recur. Distinguish confirmed causes from open questions.
- **Follow-up** — state what to change, when to apply it, and how to tell it worked. For repeated verification, state what warrants another run and what allows delivery to proceed.

Add a link and a one-line description to the index below.

## Index

- [Async wait verification outgrew the release scope](async-wait-reverification.md) — how to set release checks, run targeted retests, and stop when the agreed checks are satisfied.
