# Daily receivables operations

## Walk through the demo

1. Open **Demo workspace** from the workspace menu. Choose **Analyze pending** if available. On the first scheduled check each local day, the worker analyzes any remaining pending cases.
2. Open **Overview**. Follow the invoice link for Atlas Works. Expand **Decision evidence** to see why the agent requests more information. No message is sent.
3. In **Reconciliation**, download the demo CSV. Import that file in the same workspace. Expect an exact candidate for Atlas Works and a partial payment for Juniper Studio. The imported evidence pauses further reminders, including locally approved drafts. The stored invoice balances stay unchanged.
4. Review the date, payer, reference and amounts, enter a review note and select **Accept locally** or **Dismiss**. The first action preserves the hold. Dismissing all relevant evidence returns an invoice to review. After acceptance, reopen the invoice to read a suggested acknowledgment that leaves settlement unconfirmed.
5. In **Customers**, record a note, choose English or German for future drafts and record past payment dates. **Analytics** recalculates the scenarios. In **Settings**, ask “How should we handle partial payments?” to retrieve passages from the local policy library.
6. In **Activity**, inspect routing, model and rule decisions, timestamps and OpenTelemetry durations. **Refresh report** regenerates today's snapshot without importing Gmail or sending anything. The queue is live. The archive retains one snapshot per day for the latest 90 recorded days.

## Inputs and permissions

Use trusted synthetic data. Statement files must be UTF-8 CSV using this exact header. Use a single company per import, ISO dates, positive decimal amounts with at most two fractional digits, and stable transaction IDs. The import limit is 50 KB and 200 new entries.

```csv
transaction,date,company,customer,invoice,currency,amount
TX482,2026-01-05,demo,Atlas Works,INV-102,USD,1820.00
TX901,2026-01-05,demo,Juniper Studio,INV-101,USD,500.00
```

The company is the Odoo company ID or demo. The case-insensitive customer name, invoice reference, currency and company must agree. Multiple transfers can cover one invoice. Excess amounts, ambiguous links and conflicting evidence require manual investigation. Duplicate IDs with changed fields reject the batch. Identical previously imported rows are skipped. A stale invoice version or changed aggregate prompts rechecking. A matching name is insufficient to establish the payer's identity. Verify the statement with accounting.

Company analysts import statements, prepare drafts, set language preferences and record notes and payment history. Reviewers decide on candidates and maintain workspace guidance. A statement importer cannot accept their own proposal in company mode. Viewers can inspect the records. The development owner can simulate both roles. The operations store is isolated per workspace. Customer history uses company and Odoo partner ID, falling back to individual invoices when no partner ID is available. Guidance in the development library is shared across its companies. Use a dedicated managed profile for company isolation.

The daily Gmail option requires a configured local development mailbox. It is off by default. Enabling it authorizes the next scheduled daily review to import matched replies. A new matched message may replace an unsent local decision. Check the activity log for incomplete imports. Company profiles do not expose Gmail, document upload or the operator CLI. PDF evidence in the development UI uses text extraction and falls back to Poppler and Tesseract for scanned pages. Install English and German language packs. Review every field independently. Multiple detected amounts are shown as candidates.

## Execution and limits

- LangGraph coordinates invoice routing, statement comparison, collections triage and forecasting. The local model selects a permitted tool for unstructured replies. Deterministic checks govern evidence holds and monetary comparisons. The scheduler uses the existing PostgreSQL refresh queue or the local SQLite scheduler. Daily review needs a running worker. The date comes from the host.
- A missed check means an invoice remained overdue after its scheduled date. A check date is a human-entered proxy for the promise date. Verify the original correspondence. A disappearing invoice is not treated as proof of payment.
- Risk is a transparent priority score capped at 100. It adds up to 45 overdue days, 30 points for a missed check, 15 for a dispute and up to 25 from the late share of recorded payments. It is not a calibrated default probability. The queue prioritizes evidence and workflow state before the score.
- Cash scenarios are cumulative, separated by company and currency. Holds, disputes, missed checks and in-progress deliveries are excluded. Scheduled dates take precedence. With at least three historical payments, the estimate uses median lateness less current age, with a one-day minimum. Other eligible balances assume 45 days from today. Accuracy on real collections has not been measured.
- Reviewer feedback reappears as guidance on future drafts. Explicit language preferences alter future templates. No model weights are retrained. The default library contains example instructions. For semantic retrieval install the local all-minilm model in Ollama. The local model recommends a passage from the top three and the UI presents the original text. A direct title match takes precedence. Queries use local cosine similarity or the pgvector distance operator if the vector extension already exists in the PostgreSQL public schema. No remote vector store is used.
- The dashboard exposes recent per-process OpenTelemetry span durations without exporting customer data. Invoice traces and workspace events persist in the database. The read-only daily_briefing MCP tool returns the current queue and scenarios. Refresh the workspace once after upgrading before using this tool.
- This is a small-team pilot. The operations table stores one versioned JSON document per workspace. Bank imports, audit history and notes need a retention policy and normalized storage before large deployments. There is no live bank feed, automatic matching across multiple invoices, automatic payment posting or automatic email delivery.

## Checks

From the repository root with the Python environment active, install the pinned dependencies and the optional test packages, then run the checks. Chrome is required for the browser checks.

```sh
python -m pip install -r requirements-managed.txt reportlab playwright
python -m unittest -q
python validate_operations.py
python validate_ui.py
python validate_approval.py
```

Use a dedicated empty database for validate_storage.py. Set FLOW_EXPECT_VECTOR=1 only for a test database with pgvector installed. The suite also runs with standard PostgreSQL.
