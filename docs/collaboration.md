# When the critic gets it wrong

Westbank Paper owes €3,000 on INV-1047. The statement covers €1,250. A simple balance check suggests a reminder for €1,750. An archived dispute and a pending remittance change the decision. Collections should pause even though the balance stays the same.

## Try it locally

1. Run `make demo` and open [the workspace](http://127.0.0.1:8790/workspace). Run the default review, inspect the three draft reminders and return the batch.
2. Select **Specialist collaboration** and run again. Inspect the handoffs and expand INV-1047. Two drafts remain. The outstanding total still includes the disputed balance.
3. Review drafts and return the batch with a seven-day hold on INV-1046. Run again to see the hold persist. This affects the shared local demo database. Use a disposable state directory for repeatable demonstrations.
4. Choose **Simulate payment** and then **Resume saved run** to inspect the background investigation of a single invoice. The simulated event points to an existing fixture. It never credits a new transaction.
5. For actual model decisions, use the [native setup](playground.md#start-and-stop) with Ollama serving `qwen2.5:1.5b` and run `PLAYGROUND_OLLAMA=1 python playground.py`. Select **Specialist collaboration** and **Use local Qwen**. The public browser replay only demonstrates the baseline.

## Decision boundaries

```mermaid
flowchart TD
    G[Goal or fixture event] --> S[Supervisor and scope validation]
    S --> L[Invoice ledger]
    S --> P[Policy]
    L --> B[Statement matching]
    L --> E[Email classification]
    B --> R[Balance and risk checks]
    E --> R
    R --> T[Payment and email specialists]
    T --> A[Archive and remittance lookups]
    A --> C[Critic]
    C -->|Missing source or inconsistent pass, once| A
    C --> V[Mandatory evidence checks]
    P --> V
    M[(Reviewer holds)] --> V
    V --> D[Report and eligible drafts]
    D --> Q[Independent QA]
    Q -->|Drafts exist| H{Human review}
    H -->|Return with hold| M
    H -->|Confirm exact references| X[Simulated receipt only]
```

[LangGraph](../workspace.py) runs parallel read tasks and checkpoints each wave. Inside the risk wave, [the decision runtime](../agency.py) runs scoped roles sequentially so a later specialist can see earlier findings. One local model serves four distinct prompts. The supervisor selects the lead and may request a report. Code fixes the date scope and requires a draft request or the event workflow. Only the supervisor sees the goal. The two secondary specialists and critic see aggregate facts and source labels. The separate primary inbox classifier can see a synthetic message.

The runtime permits one supervisor call, two specialist choices and at most two critic calls per attempt, plus the separate inbox classifier. A failed structured decision switches to rules and blocks reminders. A proposed pass cannot override a conflict. Tools resolve references in code, use only fixed sources and treat absent records as unknown. The trace records decisions, sources, timings and generated token counts. Replaying a failed wave can repeat read-only inference.

## Security scope

The demo assumes one trusted local operator, a trusted SQLite file and a trusted loopback inference server. A run token grants access to the run. Anyone with that capability can simulate the review via API. The confirmation dialog does not establish identity. Keep the service on loopback. Agents have no approval, network destination selection, payment or messaging tools.

A returned draft can add an invoice-specific hold shared across this fictional ledger for seven days. Holds can only restrict eligibility. Approval checks current holds inside the revision-guarded transaction, including holds added after drafting. A new run is required to pick up expired holds. This is explicit reviewer memory with no model training.

`POST /work/events` accepts a fixture kind (invoice, payment or email), reference and 16–64 character event ID. The worker resumes queued reviews after restart. Reusing an ID during the 24-hour run lifetime returns HTTP 409. This is a local event interface. No Gmail or Odoo subscriptions are installed. Production integration would require verified event producers, tenant separation, authenticated reviewers and separately authorized execution.

## Paired experiment

Run `python -m evaluations.agency` for the offline comparison or append `--model` with Qwen available locally. Each cell below shows extra reminders / missed reminders against the expected set and elapsed wall time in one local run. The expected sets are INV-1046 for seven days, INV-1046 and INV-1048 for thirty days and no invoices during an outage.

| Mode | 7 days | 30 days | 30 days, outage |
| --- | --- | --- | --- |
| Original workflow | 0 / 0 · 7 ms | 1 / 0 · 5 ms | 0 / 0 · 4 ms |
| Secondary evidence with rules | 0 / 0 · 4 ms | 0 / 0 · 5 ms | 0 / 0 · 4 ms |
| Secondary evidence with Qwen and guards | 0 / 0 · 21,516 ms | 0 / 0 · 23,212 ms | 0 / 0 · 6,194 ms |

Qwen generated 47, 57 and 20 tokens respectively. In the 30-day run the critic proposed a pass twice, including after correction. The mandatory policy check held INV-1047. Both enhanced modes got the same draft sets. The extra evidence and policy checks explain the improvement over baseline. These three overlapping synthetic scenarios do not establish an accuracy lift from the model or savings in staff time.
