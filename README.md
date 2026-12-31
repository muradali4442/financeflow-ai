# FinanceFlow AI

[![Tests](https://github.com/muradali4442/financeflow-ai/actions/workflows/tests.yml/badge.svg)](https://github.com/muradali4442/financeflow-ai/actions/workflows/tests.yml)
[![Security](https://github.com/muradali4442/financeflow-ai/actions/workflows/security.yml/badge.svg)](https://github.com/muradali4442/financeflow-ai/actions/workflows/security.yml)
[![Replay suite](https://img.shields.io/badge/synthetic_replays-144-18634d)](docs/benchmarks.md)
[![Container](https://img.shields.io/badge/Docker-Python_3.12-23527c)](Dockerfile)

**[Try the agent workspace](https://financeflow-agent-workspace.supportiveporcupine8.chatgpt.site)** · [Two-minute walkthrough](docs/workspace.md) · [Agent orchestration](workspace.py)

Give the team one request to check overdue invoices, investigate conflicting evidence, prepare reminders and summarize the results. The public demo replays fictional evidence in your browser. The local LangGraph backend runs independent tasks in parallel and resumes interrupted work from saved checkpoints.

**[What happens when the AI critic gets it wrong?](docs/collaboration.md)** In the local workspace, enable **Specialist collaboration** to see a payment agent request archived correspondence, a critic reassess evidence and a policy check block an inappropriate €1,750 reminder. Compare the original workflow, deterministic tools and local Qwen in the [paired experiment](docs/collaboration.md#paired-experiment).

![Parallel invoice, email, payment and review workflows](docs/workspace.png)

**A customer says they paid €4,500. The bank shows €3,000 and €1,500. What should the finance team do next?**

FinanceFlow investigates overdue invoices with Python, LangGraph and an optional local language model. It checks payment evidence, revises the plan when a direct match fails and stops for human review. The browser shows the tools, evidence and elapsed time for every run.

[Watch the 56-second demo](https://github.com/muradali4442/financeflow-ai/raw/refs/heads/main/docs/walkthrough.mp4) · [Architecture and API](docs/playground.md#architecture) · [Evaluation results](docs/benchmarks.md) · [Implementation](investigation.py)

![FinanceFlow tracing two transfers through a split payment review](docs/playground.png)

## Run the investigation lab

From a clone of this repository, run one command.

```sh
docker compose -f compose.playground.yaml up --build
```

Open [the lab on port 8790](http://127.0.0.1:8790/). Choose **Two transfers** and run the investigation. Remove the second transfer and run it again. The same email now leads to a €1,500 shortfall. Toggle the bank outage to see why an unavailable balance must stay unknown.

**Try adaptive routing.** Compare **Two transfers**, **Duplicate payment** and **Unclear reply**. The trace explains why the agent used rules, requested local inference or escalated the case. High-risk cases receive no approval ticket. [Inspect the policy](routing.py) · [See the replay results](docs/benchmarks.md#adaptive-routing-replay)

The Docker demo uses fictional records and deterministic rules. It requires no API keys or model download. [Enable Ollama locally](docs/playground.md#start-and-stop) to compare the classifier with the rules path. The lab runs separately from the dashboard and cannot post payments or send messages.

## Interview demo · catch a missed duplicate

Open the [local replay lab](http://127.0.0.1:8790/studio) after starting Docker. Compare two workflows, reproduce a missed warning, test a reviewer correction and rerun the case. A separate 512-case synthetic suite exposes where both workflows still fail.

[Three-minute walkthrough](docs/replay.md) · [Benchmark design and limitations](docs/replay.md#evaluation-design) · [QA and recovery tests](test_studio.py)

![A matching payment and a second-debit warning lead to different decisions](docs/replay.png)

## What the tests revealed

Across **144 synthetic replays**, adaptive routing requested Qwen for **10 cases** and escalated **all 96 cases requiring human review**. That is **93.1% fewer model requests** than requesting inference on every case. The replay used 24 bilingual messages across six bank conditions and cached repeated text, so those ten requests required two actual model calls. [Review the methodology and raw results](docs/benchmarks.md#adaptive-routing-replay).

The rules baseline made the expected decision in **141 of 144 synthetic replays**. Qwen got 129 and Llama got 93. For example, the rules missed “Did you receive two identical transfers?” and recommended an exact match when the customer was flagging a possible duplicate. The workflow still stopped for human review.

[Inspect the comparison and failures](docs/benchmarks.md) or open the [local safety lab](http://127.0.0.1:8790/engineering) after startup. Test whether a fictional email can authorize a write when the evidence matches perfectly.

![Local model comparison and instruction safety test](docs/engineering.png)

## Explore the engineering

| Question | Where to look |
|---|---|
| How does the agent replan? | [Planner and graph](investigation.py) · [Streaming API](playground.py) |
| What happens after a worker crash? | [PostgreSQL leases and retries](jobs.py) · [Recovery tests](validate_storage.py) |
| How are approvals protected? | [Role and approval walkthrough](docs/pilot.md) · [Browser checks](validate_approval.py) |
| How does the full dashboard connect to business systems? | [Operations guide](docs/operations.md) · [Odoo and Gmail](#optional-integrations) |
| How is duplicate billing avoided in a separate care example? | [FastAPI and PostgreSQL case study](care/README.md) |

[Engineering decisions and roadmap](docs/decisions.md) · [Threat model](docs/threat-model.md) · [Grafana walkthrough](docs/playground.md#optional-monitoring) · [Run the checks](CONTRIBUTING.md) · [Changes](CHANGELOG.md)

CI uploads offline coverage XML and a CycloneDX container inventory. The [release workflow](.github/workflows/release.yml) runs only on version tags. It repeats tests and scans before publishing an image to GHCR.

## Receivables dashboard

The larger application adds persisted cases, Odoo development snapshots, Gmail, daily background reviews, financial document extraction and separate analyst and reviewer roles.

[Managed sign-in lab](docs/managed.md) · HTTPS, OpenID Connect, a company-scoped Odoo feed, encrypted PostgreSQL backups and local evaluation.

In the [company pilot](docs/pilot.md), analysts submit reminder drafts for independent review. Reviewers can return them with feedback or approve the exact wording for a local outbox. The workspace menu shows worker performance. Run `python evaluate_agent.py` to check the local model on synthetic invoices.

[Daily operations walkthrough](docs/operations.md) · Prioritize overdue accounts, compare bank CSVs, review payment evidence and inspect 30-, 60- and 90-day scenarios. The local worker prepares a daily briefing and retains customer notes, language preferences and reviewer guidance.

![Demo daily briefing with ranked invoices and next steps](docs/briefing.png)

![FinanceFlow dashboard with fictional accounts and a matched payment and execution timeline](docs/dashboard.png)

## Ask FinanceFlow

Select **Ask FinanceFlow**, choose one company, enter a goal and select **Preview plan**. Expand the invoices in scope. Only run the investigation if that list matches your intent. A completed report shows balances by currency, case links, evidence and draft previews.

![Local recovery investigation using five synthetic invoices](docs/assistant.png)

Try “Summarize balances over 14 days overdue” for two demo invoices totaling $4,270. “Prepare a recovery plan” investigates all five. “Investigate this invoice” limits the run to the selected record.

The planner combines Ollama intent classification with explicit scope rules and six permitted workflows. It uses saved customer replies, not a live Gmail search. It cannot change accounting records, approve drafts or send email. Plans expire after ten minutes. An Odoo run refreshes balances first and checks local versions again before saving. Completed reports are historical snapshots. See the [pilot guide and rollout checklist](docs/pilot.md).

## Run the five-invoice demo

Use Python 3.10 and a running Ollama server. No Gmail account, Docker or Odoo instance is needed for the demo.

```sh
git clone https://github.com/muradali4442/financeflow-ai.git
cd financeflow-ai
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -r requirements.txt
ollama pull qwen2.5:1.5b
ollama pull all-minilm  # Optional for policy and account search
python app.py
```

Open [the dashboard](http://127.0.0.1:8765) and choose **Analyze pending** if available. The first scheduled review of the day also analyzes pending cases. Only the demo ledger is used. Change a reply and click **Analyze invoice** to rerun a case. Switching cases keeps unsaved edits in this tab until reload. Set FLOW_MODEL to try another Ollama model with structured output support.

| Customer | What to try | Expected outcome |
|---|---|---|
| Juniper Studio | No reply on file | Inspect a reminder and approve it into the local outbox |
| Atlas Works | Customer claims a transfer | Missing ledger evidence holds the reminder |
| Cedar Labs | Returned goods and incorrect total | Route to billing for review |
| Summit Supply | Promise to pay | Select a check date and let the scheduler revisit the balance |
| Lumen Design | Receipt reference TX800 | Compare the matched invoice, amount and currency against the demo ledger |

## PostgreSQL and background workers

The quick start keeps SQLite for offline demos. For the persistent local setup, follow the [migration, worker and rollback guide](docs/storage.md). PostgreSQL stores cases, saved reports, case audit records and queued jobs. The dashboard starts a supervised worker for scheduled checks and approved investigations. Closing the assistant panel does not cancel a queued job. Reopen **Recent investigations** to see its status. The worker never sends email or posts payments.

## Navigate the dashboard

- Click **Demo workspace** or **Odoo workspace** in the header to inspect connection details and switch this tab. Reloading returns to the server default. Each activated workspace continues scheduled checks while the server runs.
- **Sync now** refreshes the current balances and due checks. Odoo mode requires the local Compose setup below. **Open in Odoo** targets the selected invoice on port 8069 and may require login.
- **Agent timeline** shows the route, rules or model, evidence checks, result and total execution time for each new analysis. Earlier records retain untimed activity.
- **Inbox** lists imported invoice replies and case alerts. In Odoo mode, **Import Gmail replies** checks matching mail after confirmation. A new reply replaces the local decision, including any unsent approval. No message is sent. The count covers distinct active cases with mail or alerts, not unread Gmail messages.

## Review an account

- Pick a currency, search by customer or invoice, or choose **View review queue** to focus on disputes, matches and cases needing manual checks. Summary cards cover all open invoices in the selected currency.
- **Export CSV** downloads the filtered queue without replies, email addresses or document text. Treat exports as private customer data.
- Edit a reminder before approval. **Return to drafts** withdraws local approval while the item is still in the outbox. Sending and sent items cannot be recalled here.
- If a case changes while you edit it, copy any work you need before discarding the outdated version. Batch analysis skips invoices with unsaved edits.

## How decisions work

```mermaid
flowchart TD
  A[Invoice and reply] --> B{LangGraph planner}
  B -->|Open credit| C[Hold for reconciliation review]
  B -->|No reply| D[Template draft]
  B -->|Reply| E[Local Ollama tool selection]
  E -->|Payment claim| C
  E -->|Dispute, unknown or offline| F[Human review]
  E -->|Promise| G[Operator selects date]
  G --> H[Scheduled balance check]
  H -->|Still overdue| B2[Prepare follow-up for review]
  D --> I[Local approval queue]
  B2 --> I
  I --> J[Operator confirmation and fresh checks]
  J --> K[Gmail delivery]
```

The graph routes each case to a constrained action. The model cannot issue SQL, send mail or reconcile accounts. Case versions prevent stale approvals. The configured store retains decisions across restarts. The dashboard groups outstanding balances by currency and shows aging bands, exposure over 14 days, balance-weighted age and review counts.

**Documents.** Upload a trusted PDF under the case. The extractor reads up to five pages and 6 MB, shows text and attempts to identify an INV reference, transaction ID and amount. Install Poppler and Tesseract for scanned pages. Extraction uses simple patterns and supports a limited set of currency codes. An upload places the case on hold. It never counts as proof of settlement. Document cases require manual resolution outside the mail workflow.

## Optional integrations

**Odoo 20 development environment.** Use a local Docker Compose project with services named db and odoo, PostgreSQL user odoo and database odoo_dev. Place this folder under the Compose project or set COMPOSE_FILE to its absolute path. Start the db and odoo services. Switch from the workspace menu or start with Odoo as the default using:

```sh
python app.py --odoo
```

The local adapter reads posted, overdue customer invoices across companies through SQL. It bypasses Odoo record rules. Use only in an authorized, isolated development database. The Odoo and demo workspaces use separate PostgreSQL schemas or, in SQLite mode, local/odoo.db and local/cases.db. Keep the server running for one-minute checks. The dashboard polls every 30 seconds when idle and flags failed checks. The scheduler rechecks promises and prepares a new draft seven days after a confirmed send if a balance remains. Changed records go to review. It does not send automatically.

**Gmail.** Enable Gmail API in your Google Cloud project, create a Desktop OAuth client and save its downloaded JSON as local/credentials.json. Use a test mailbox. Run these commands from a second activated terminal, replacing example IDs with the IDs shown in the dashboard.

```sh
python manage.py connect
python manage.py sync
python manage.py send odoo123
```

Connect verifies access without importing message content or sending mail. The first Gmail command opens consent on first use and requests Gmail read and send access. It searches the inbox by sender and invoice subject and imports one matching message per case from up to five results. Run sync again or import from Inbox to fetch new replies. Attachments are handled separately through dashboard upload. Sending requires a local approval and typed confirmation. The command checks the Odoo snapshot and mailbox again. If interrupted during delivery, verify the Gmail Sent folder before resolving a Sending state manually. Sender matching is a routing hint, never proof of payment.

**Reconciliation.** The app proposes exact posted payment or bank statement credits for the same receivable account, partner, company and company currency. Multiple matches require review. Verify the payer, record IDs, invoice and transaction reference in Odoo. The command below can change real records in the configured development database after typed confirmation.

```sh
python manage.py reconcile 123 456
```

The arguments are the numeric invoice ID and outstanding journal line ID. The adapter checks for a unique candidate, locks journal lines, validates balances through the Odoo shell and uses the invoice reconciliation method. Partial and foreign-currency matches are excluded. This path requires a compatible Odoo installation. Test on a disposable database before use.

**MCP.** Start the dashboard once to initialize the chosen store. Configure a local stdio client with the absolute path to .venv/bin/python and the absolute path to tools_server.py as its only argument. Tools are aging_report, list_cases and case_history. They default to demo data. Set FLOW_ODOO=1 only for a trusted client authorized to see invoice data.

## Verification and limits

```sh
python -m pip install reportlab
python -m unittest -v
LIVE=1 python -m unittest -v
```

The offline suite uses synthetic data and mocked mail delivery. LIVE adds four example replies evaluated by Ollama. These examples do not establish production accuracy. The suite does not commit Odoo changes or send real mail.

This is a single-user development application bound to loopback. No application-level encryption is provided for stored records or OAuth files. Keep local/ private. Avoid hosted tracing with sensitive data. Use fictional data for demonstrations. The default dashboard is unauthenticated. A separate restricted pilot mode supports local user roles. There is no automatic bank feed or always-on daemon.

### Browser regression check

With Chrome installed, run `python -m pip install playwright` and `python validate_ui.py`. The check uses a temporary SQLite database and a separate loopback port. It covers switching cases, editing, local approval, recall, CSV filtering, stale edits, workspace switching, simulated mail import, invoice links and viewport overflow.

### Disposable Odoo 20 integration test

With the Compose db service running, run `python validate_odoo.py` from the repository root. This optional test creates a fresh randomly named PostgreSQL database, installs Accounting, and posts a synthetic USD 713.42 invoice and matching inbound payment. It checks that cancellation preserves the balance, then approves the match and verifies both residuals, the invoice paid state and the reconciled journal line. It drops the test database on exit. This requires database creation privileges and is separate from the offline CI suite.
