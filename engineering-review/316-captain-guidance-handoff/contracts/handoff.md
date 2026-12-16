# Proposed CLI and skill contract

Names describe the proposed public command family. Use the existing Click text/JSON conventions and current context tokens for execution-state writes.

| Operation | Inputs and preconditions | Observable result |
| --- | --- | --- |
| `lb agent guidance-handoff inspect` | Stable Captain selection | Handoff ID, phase, scope, focus evidence status, and recovery status. No external effect. |
| `lb agent guidance-handoff start` | Current execution context, operation ID, exact task and Sailor binding, verified initialization readback | A success receipt only after focus is actually observed on the matching live Sailor. An ambiguous outcome exposes a held pending operation. |
| `lb agent guidance-handoff return` | Current handoff ID and generation and explicit Admiral authorization from the trusted operator invocation | A durable return receipt and recovering phase. Advancement remains held. |
| `lb agent guidance-handoff finish-recovery` | Current return receipt, completed inquiry, matching and synchronized task-record evidence | A release receipt after rereading the authoritative report and verifying the current gate. A stale or incomplete result fails closed. |

The skill gathers the initialization material and actively queries the Sailor and available authorized evidence on return. Every recovery report explicitly lists the guidance, actions, decisions, and remaining work. Missing information must be resolved before release. Inspection, passive observation, and recovery reads/writes are allowed while held. Ordinary handler outputs may record observations but cannot cause a turn to send, dispatch, start, or progress work.

Following the return command, the Captain can record the recovery report on the bound task under the document edit contract, then run `log sync-state` and read the report back. The release command validates the report and unchanged execution generation. An operator returning focus, invoking an ordinary Task resume, delivering an error, or supplying a report without the explicit trusted return does not authorize release.

The handoff is enabled only where the CLI and skill are pinned together, every write-capable launcher that can advance this Captain honors the gate, and the adapter can verify the actual focused pane and live binding. Old launchers are baseline subjects in isolated verification. Existing authorization, binding, token, and unknown-delivery checks still apply after release.
