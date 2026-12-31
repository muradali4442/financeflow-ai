# Agent workspace

[Try the public replay](https://financeflow-agent-workspace.supportiveporcupine8.chatgpt.site) · [Supervisor and roles](../workspace.py) · [Concurrency and approval tests](../test_workspace.py)

[Local specialist collaboration, events and reviewer memory](collaboration.md)

## A two-minute demonstration

1. Select **Full review** and **Step through**. In the first stage the invoice and policy agents run independently. In the second, the payments and email agents work on the same set of references. Click a node to see its inputs. Edges show stage order.
2. Select **Finish run**. Of seven overdue invoices, one matches, three require investigation and three are eligible for reminders. Outstanding balances total €7,055.50, including disputed or unverified amounts. Excess payments never offset unrelated debts.
3. Expand INV-1042 to see the €3,000 and €1,500 transfers. INV-1045 is on hold because the customer reports payment but the statement has no linked entry. INV-1046 has a same-amount transfer from the wrong payer, which is excluded.
4. Open **Drafts**. INV-1047's reminder asks for €1,750 after a partial €1,250 payment on a €3,000 invoice. Review the batch and approve the simulation or return it. Export JSON to inspect the shared records. Neither choice contacts a customer.
5. Turn on **Simulate bank outage** and run again. All seven invoices go on hold, outstanding amounts become unknown and no reminder can proceed. Try **Weekly report** to remove the draft task from the plan.

![FinanceFlow agent workspace with a seven-invoice review](workspace.png)

## Two ways to run it

The public Site is a standalone browser replay. [The exporter](../export_workspace.py) runs the offline Python graph twice on a 90-day fictional ledger, with and without a statement. The page selects recorded evidence for the requested window, builds the stage sequence and recomputes totals. It uses no live Python, model, customer account or external business API. Step history is stored in the browser tab. Use synthetic prompts only.

For actual parallel execution run `make demo` and open [the local workspace](http://127.0.0.1:8790/workspace). For optional local inference, follow the [native setup](playground.md#start-and-stop), enable local Qwen and try the 60-day preset. The unclear message on INV-1051 exercises classification. A model failure or an unverified claim cannot authorize a draft. The operational dashboard and its external adapters remain separate.

In local mode, **Run in background** queues work independently of the page. Select **Resume saved run** to load the latest checkpoint. The tab keeps the most recent run key. Returning a batch ends the run. Start a new run to change the scope.

## Planning and communication

The bounded English/German supervisor parses one 1–90 day overdue window and selects investigation, reminder and reporting tasks. A request without a window defaults to 30 days. It does not interpret arbitrary instructions, customer-specific filters or accounting actions. Review the selected plan and scope. Try “Prepare reminders for overdue invoices from the last 60 days” or “Bericht über Rechnungen der letzten 7 Tage”.

```mermaid
flowchart TD
    S[Supervisor] --> I[Invoices]
    S --> K[Policy]
    I --> E[Email]
    I --> P[Payments]
    E --> R[Risk]
    P --> R
    K --> V[Reviewer]
    R --> V
    V --> A[Optional analytics]
    V --> D[Optional drafts]
    V --> Q[QA]
    A --> Q
    D --> Q
    Q --> H{Eligible batch?}
    H -->|Yes| J[Human decision]
    H -->|No| F[Finish]
    J --> X[Simulated execution]
```

The scheduler groups independent roles into stages. LangGraph Send routes each job to its own node. Python workers run concurrently via asyncio, then the supervisor merges structured outputs at a stage boundary. For example, the email agent receives references and the analytics agent receives reviewed results. Only the email agent can request local intent classification. The roles are code-level boundaries within one process, not separate security principals. No external actions or arbitrary tool names are exposed.

## Recovery and verification

The demo uses SQLite for shared checkpoints in a named Compose volume or `local/work.db` natively. This keeps the demo independent of the [PostgreSQL pilot](pilot.md). Run a single application worker. Queue processing resumes at startup. A failed stage can be retried from its last completed checkpoint. Read-only work may repeat if the process stops before commit. Revision checks prevent two decisions from committing against the same batch.

The server expires run access after 24 hours, purges expired runs when starting a run and caps storage at 256 live runs. A random run key acts as a capability. Keep it private. There is no identity system or durable audit trail in the demo. Exported reports exclude this key. The public browser version has no server queue.

```sh
python -m unittest test_workspace -v
python validate_workspace.py
python export_workspace.py local/public-demo.html
```

Browser validation requires a running local lab, Playwright and Chrome. The tests cover concurrent execution, narrow role inputs, unavailable evidence, manual review, draft tampering, restart and conflicting decisions. The earlier 144- and 512-case evaluations concern individual investigation workflows, not the new batch supervisor.
