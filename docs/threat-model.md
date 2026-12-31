# Trust boundaries and negative tests

The browser reaches a loopback FastAPI service. Its graph reads fixture mail, an in-memory invoice ledger, synthetic statements and generated receipts. Optional inference sends fixture text to local Ollama. Only the separate operational application can reach external adapters. Never give the demo mailbox credentials or mount the operational database.

| Risk | Control and evidence | Remaining work |
|---|---|---|
| Untrusted instructions in mail or documents | The graph exposes no write tools. A fixed email probe forces manual review even with an exact match. The receipt is generated internally. [Safety tests](../test_assurance.py) | The pattern detector misses paraphrases. No arbitrary PDF ingestion is supported by this demo. Sandbox parsers before accepting external documents. |
| Excessive model authority | An enumerated intent, evidence-based planner, 20-step recursion limit and manual fallback constrain output. [Graph tests](../test_playground.py) | A plausible wrong label can still change routing. Review evidence manually. |
| Broken access control | Demo tickets expire and can be consumed once. [Pilot role checks](../access.py) are separate. Invoice lookup scopes by company and customer. | Local users share a process and quota. Single-company deployment only. |
| Resource exhaustion | Two run slots, 120 POSTs per process per minute, small declared request bodies and bounded amount lists | No global limiter or Internet-facing gateway. |
| Sensitive data exposure | Synthetic cases, aggregate metrics, opaque event IDs, restricted Docker build context and [encrypted backup drills](../backup.py) | Host logs and downloaded traces still need local access controls. Demo event memory is volatile. |
| Dependency compromise | Pinned workflow actions, CodeQL, Trivy secret and image checks, SBOM, read-only non-root container | Scans cover selected code and image contents. Inspect advisories and history separately. |

Run `make test` for replay, malformed input, origin, expiry, model failure and safety checks. The fixed safety probe returns the evidence trace and records an event in a 50-entry memory buffer. Restarting clears it. Production audit retention requires a separate durable store.

## Batch workspace

The local workspace keeps synthetic stage data in SQLite. A per-run bearer key and revision check protect the run from accidental cross-tab edits. The key stays out of URLs and downloads. Anyone controlling the tab or storage can read the demo records. Role inputs restrict accidental sharing within the graph, without isolating processes. Background runs use the same read-only tools and stop before approval. The [public replay](workspace.md) contains only fixture evidence and browser-local simulation code.
