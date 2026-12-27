# Engineering decisions

## ADR 001 · Keep payment authority outside inference

**Accepted.** An email can describe a dispute, a duplicate or an unrelated request. Its text cannot prove a bank settlement. The model returns one intent. The graph queries scoped evidence, checks decimal amounts and proposes a review. All graph paths stop there. A missed duplicate can still lead to an incorrect recommendation. This is why the benchmark scores both intent and routing.

```mermaid
sequenceDiagram
    actor Reviewer
    participant API as FastAPI
    participant G as LangGraph
    participant E as Fixture ledger and statement
    Reviewer->>API: Run split-payment case
    API->>G: Validated inputs
    G->>E: Check company, customer and reference
    E-->>G: €4,500 due, two transfers
    G->>G: Replan and combine €3,000 + €1,500
    G-->>API: Review proposal and evidence
    API-->>Reviewer: NDJSON trace and one-use ticket
    Reviewer->>API: Approve or return
    API-->>Reviewer: Simulation receipt, zero external writes
```

## ADR 002 · Separate reproducible CI from local inference

**Accepted.** CI replays the rules path and compares the complete mismatch report with the checked-in snapshot. Model comparisons run manually on the same fixtures so CI needs no model download or GPU. Model drift can go undetected until the snapshots are regenerated.

## ADR 003 · Isolate the demo

**Accepted.** The container uses in-memory SQLite fixtures, no customer mounts and a non-root process. Durable approvals, PostgreSQL recovery and authenticated operator access live in the separate pilot. This makes the demo repeatable while leaving real deployment verification to separate tests.

## Roadmap

1. Collect a separately authored, blinded evaluation set with more invoice structures and supported languages.
2. Compare abstention and escalation rates against review time measured in a controlled user study.
3. Exercise collector-based tracing across an isolated worker and a disposable database before enabling any remote telemetry.
