# Single-company evaluation guide

This is a supervised local pilot. Use synthetic records on a trusted workstation. Do not expose the HTTP listener, forward its port or connect it to a production ERP. The development mode reads multiple companies and has no authentication. Stop that mode before sharing the workstation with pilot users.

## Run a restricted instance

Use the Odoo 20 development Compose environment described in the README and activate the Python environment. Identify the authorized numeric company ID in Odoo. The example uses company 1. Set the environment variable for every command in the same shell.

```sh
export FLOW_COMPANY_ID=1
python access.py alex analyst
python access.py sam reviewer
python access.py lee viewer
python access.py list
```

Follow the [PostgreSQL setup](storage.md) with the company profile selected. Then run `python pilot.py check` and `python pilot.py start`. This launcher requires the company ID, analyst and reviewer roles, private account and connection files, active PostgreSQL, a local model and an accessible Odoo snapshot. It checks every returned company ID. It does not install a system service. The ordinary `app.py` entry point remains available for development.

Passwords are entered interactively and salted scrypt hashes are stored in the company directory. To change a password or role, rerun the appropriate access command. To revoke access, run `python access.py alex remove`. Do not reuse account names because history is keyed by name. Use separate private browser sessions and close them completely after use. The browser caches Basic credentials.

Open http://127.0.0.1:8765 and verify the company, username and role under **Odoo workspace**. The company profile uses a separate [PostgreSQL schema](storage.md) or its own SQLite file under local/company-ID and restricts the snapshot query. A mixed-company refresh fails. Keep OS access to this folder and the Docker daemon restricted to administrators. HTTP roles cannot protect the host from someone with shell access.

| Capability | Viewer | Analyst | Reviewer |
|---|---|---|---|
| Read company cases and export CSV | Yes | Yes | Yes |
| Check balances and run investigations | No | Yes | Yes |
| Analyze replies and schedule checks | No | Yes | No |
| Edit and submit a draft | No | Yes | No |
| Return with feedback, approve or recall locally | No | No | Yes |

Gmail, document upload, demo switching, the operator CLI and MCP launch are disabled in this profile. Local approval cannot send mail. The audit table records successful dashboard case mutations with timestamp, account, action, case and prior version. It is not immutable and does not cover exports or all system activity.

## Review and monitoring

An analyst opens a Draft, edits it and chooses **Submit for approval**. A different reviewer filters by **Awaiting approval**, reads the exact wording and approves it locally or selects **Return with feedback**. The analyst can then revise and resubmit. An invoice reanalysis invalidates the submission. A local recall requires another submission. Reviewers cannot change the approved text. Development mode retains its single-user controls.

Open **Odoo workspace** for the past 24 hours of completed investigations, mean time from enqueue to completion, failed jobs and retries. Run `python pilot.py status` for JSON reporting against the selected Odoo store. Exit 0 means the worker heartbeat is current and the last successful balance check is under three minutes old with no current sync failure. Exit 1 signals degraded health and 2 indicates a check error. Inspect historical failures separately. This check does not exercise model inference.

## Regression checks

Run `python evaluate_agent.py` with local Ollama. Ten synthetic examples cover three rules-based paths and seven model-routed replies. The report lists tool choices, elapsed times, outcomes, incorrect drafts, false matches and unsupported TX references in the generated note. Offline inference fails the check. These fixtures cannot establish accuracy on company records or detect every invented claim.

With Chrome and Playwright installed, run `python validate_approval.py` to exercise three separate browser sessions against temporary accounts. Run `python validate_ui.py` for the general workflow and layout checks. Both use temporary data.

## Acceptance checks

1. Confirm the login prompt and verify the queue contains only the intended company. Confirm a viewer cannot approve a draft. Confirm the analyst and reviewer have different controls.
2. Preview an investigation as the analyst. Change an included invoice in a separate session before execution. Expect the stale plan to stop. A completed report must replay without generating a second case update.
3. Review a payment claim without corroborating credits. Expect a hold. Check any credit manually. Matching amounts alone do not prove settlement.
4. Stop the test database during a scheduled check. Verify the warning, restart the database and sync. Never treat a cached report as the current balance.
5. Stop the process before backing up the private directory. In PostgreSQL mode also back up the database as described in the storage guide. Test recovery in an isolated copy using the same profile. Never commit that directory.

## Data and operating limits

Goals and matched results can include customer information. The last 100 plans per user are retained in the configured database, with ten shown in recent history. Expiry prevents execution, not storage. Case traces and audit entries have no automated purge. Local files are unencrypted. Keep cloud tracing off. Use a trusted local Ollama installation.

The assistant supports summaries, recovery reviews, draft previews, disputes, payment reviews and payment promises. Scope options are all open invoices in one company, the selected invoice, unanswered invoices and the review queue. Only a single lower age threshold in days is supported. Arbitrary names, date ranges and amounts are not reliable filters. Check the preview. At most 100 records per plan and two simultaneous assistant requests are allowed. A two-minute execution budget is checked between cases. A model call already in progress may exceed that time. The scheduler requires a running process.

## Before handling real company data

- Replace development SQL and the privileged Odoo shell with a least-privilege Odoo service identity, enforce record rules and validate company membership end to end.
- Use PostgreSQL and replace the standard library HTTP server. Add managed identity with MFA, TLS, session expiry, request throttling, encrypted storage and tested tenant separation. The PostgreSQL care example is independent.
- Monitor the existing job queue externally. Add recovery for ambiguous deliveries, central audit storage, scheduled encrypted backups, recurring restore drills and incident alerts.
- Define retention and deletion policies. Review OAuth scopes, data handling and operational controls with the company. Evaluate on representative approved examples and establish release criteria for missed disputes and incorrect reminders.
- Pilot in read-only shadow mode beside staff, record discrepancies, and require separate sign-off before enabling any external writes.
