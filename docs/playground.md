# Investigation lab

The lab answers one question. When a customer says they paid, what evidence would justify the next step? All six messages, ledger rows, attachments and bank entries are fictional. There is no connection to a mailbox, ERP or bank. The workflow actually parses MIME messages and PDFs, queries SQLite, reads CSVs, compares decimal amounts and streams its decisions. The optional model runs locally.

## Start and stop

From the repository root, choose one of the following setups. Both use [127.0.0.1 on port 8790](http://127.0.0.1:8790/). The server accepts only the loopback host names on that port.

**Docker** runs the rules path. It needs no model, secrets or mounted files. The first build downloads dependencies. Press Ctrl+C to stop the foreground process and use the second command to remove the lab container.

```sh
docker compose -f compose.playground.yaml up --build
docker compose -f compose.playground.yaml down
```

**Local inference** requires Python 3.10, Ollama running locally and Qwen 2.5 1.5B. The native process offers a mode switch so both paths can run against the same evidence.

```sh
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-playground.txt
ollama pull qwen2.5:1.5b
PLAYGROUND_OLLAMA=1 python playground.py
```

## Six investigations

| Case | What to watch for | Change the evidence |
|---|---|---|
| Two transfers | €3,000 and €1,500 cover one €4,500 invoice. The planner selects the aggregation tool. | Enter 4500 to skip aggregation. Enter 3000 for a €1,500 shortfall. |
| Damaged goods | A €350 deduction and a damage report require billing review. | Enter 12800. The delivery issue still requires attention. |
| Duplicate payment | Two distinct €875 transfers exceed the balance. | Simulate an outage to withhold the totals and request a retry. |
| Missing transfer | The German receipt supplies TX881. No statement entry corroborates it. | Enter 2160. The generated bank reference differs, so the case needs manual verification. |
| Combined remittance | €3,000 covers three named invoices. | Enter 2000, 1000. Multiple payments across multiple invoices require manual allocation. |
| Unclear reply | Indirect wording triggers local classification when enabled. | Compare adaptive mode with the offline rules baseline. |

## Adaptive routing

The browser opens in adaptive mode. Clear payment claims and disputes use rules. Refund requests, conflicting wording, possible duplicates and outages go to human review. Ambiguous messages may receive one local intent classification when the server has Ollama enabled. Offline or failed inference requires a human. The model cannot select tools or approve a plan.

Regardless of the classifier, the graph checks the invoice scope and statement independently. Manual outcomes, outages, excess payments and direct escalations receive no approval ticket. The playground records the handoff locally without contacting an operator. Other outcomes still require an explicit simulated decision.

## Architecture

```mermaid
flowchart TD
  UI[Browser inputs] --> API[FastAPI streaming endpoint]
  API --> P{LangGraph planner}
  P --> M[MIME parser and intent classifier]
  M --> O[Offline rules or local Qwen]
  O --> P
  P --> E[Scoped SQLite query or PDF extraction]
  E --> P
  P --> B[CSV statement comparison]
  B --> P
  P --> X[Aggregate transfers, allocate invoices or check delivery]
  X --> P
  P --> Q[Prepare evidence request or retry]
  Q --> P
  P --> R[Deterministic review policy]
  R --> H[Single-use demo decision]
  API -. NDJSON trace .-> UI
```

The planner reads the accumulated state after each tool call. It can change tool order and select additional checks. A dispute classification can trigger delivery lookup before the statement. A discrepancy can also trigger it independently. The graph has a fixed tool allowlist and a 20-step recursion limit. The model supplies one constrained intent. It cannot generate executable queries or choose external actions.

The lab imports [document and message parsing](../integrations.py) and [bank matching](../operations.py) from the larger project. It uses a fresh in-memory ledger for each investigation. The separate [operations dashboard](operations.md) handles persisted cases, customer history, PostgreSQL jobs and optional Odoo/Gmail adapters. Demo approvals do not update that dashboard.

## API quick reference

| Method | Path | Contract |
|---|---|---|
| GET | /health | Process liveness. Does not check Ollama. |
| GET | /scenarios | Synthetic cases, model name and availability of the model option. |
| POST | /run | JSON request. Returns newline-delimited JSON, one event per graph node followed by a terminal record. |
| POST | /decision | JSON with ticket and choice. Accepts approve or return once. Returns the result, decision and zero external writes. |

```sh
curl -N http://127.0.0.1:8790/run \
  -H 'Content-Type: application/json' \
  -d '{"case":"split","payments":["3000","1500"],"adaptive":true,"outage":false}'
```

Case IDs are split, deduction, duplicate, receipt, bundle and unclear. Omit payments to use the fixture or pass an empty list for no transfers. Up to eight positive amounts with at most two fractional digits are allowed. Date, payer and currency are controlled fixture fields. The outage flag simulates unavailable statement data. It does not disconnect a real bank.

Set `adaptive` to true for routing. Omitting both flags preserves the offline rules API. The separate `model` flag forces local classification for comparison and cannot be combined with adaptive mode.

The terminal record includes `route`, `reason`, `model_called` and `handoff`. A human route can follow a failed model attempt. The `ticket` field is present only for eligible plans. If unavailable is true, ignore received and difference. The UI displays unknown. A terminal error event or a stream without done has no valid decision. Downloaded traces omit the ticket.

```sh
curl http://127.0.0.1:8790/decision \
  -H 'Content-Type: application/json' \
  -d '{"ticket":"REPLACE_WITH_TICKET_FROM_DONE","choice":"approve"}'
```

Invalid requests and expired decisions return HTTP 400. Disallowed hosts and origins return 403. The process permits two concurrent runs and returns 429 when busy. Tickets live for up to ten minutes, with a 256-entry in-memory limit. Process restarts clear them. The decision response acknowledges the review and consumes the ticket. There is no persistent approval audit in this sandbox.

### Reading the evidence

The terminal record separates the review queue (`result`) from statement evidence (`bank_status`). The existing `Excess` queue also handles suspected duplicates. Only `bank_status: over` confirms that linked transfers exceed the invoice total. Try **Duplicate payment** with just one entry of 875. The amounts balance, but the duplicate claim still needs investigation.

| Bank status | Meaning |
|---|---|
| `balanced`, `short`, `over` | Linked entries equal, fall below or exceed the total. |
| `no_match` | The statement was checked and no linked transfers were found. |
| `unavailable` | The statement could not be checked. |
| `unverified_scope` | At least one invoice reference could not be verified, or none was found. |

For the last two states, `received`, `difference` and `transfer_count` are JSON null. An unverified scope also leaves `balance` null. Preserve unknown values when importing a trace.

## Trade-offs

- A fixed set of case inputs makes the demo repeatable. Arbitrary emails, incomplete invoice references and real bank integrations require separate validation.
- Each bank test includes an unrelated payer with the exact balance. Matching uses scoped fields before amounts. Real statements have messier payer names, fees and timing differences.
- The model can misunderstand a payment claim. The deterministic checks and review gate remain in place. A failed model call goes to manual review.
- Offline execution can finish in milliseconds. Use **Inspect all graph steps** or download the JSON to inspect a fast run. No artificial latency is added.
- The demo is for local evaluation. It has no production authentication or multi-user isolation. Keep it on loopback.

## Engineering views

Visit [the evaluation and safety lab](http://127.0.0.1:8790/engineering), [interactive API docs](http://127.0.0.1:8790/docs) or [Prometheus metrics](http://127.0.0.1:8790/metrics). Swagger assets ship locally. The API accepts up to 120 POSTs per minute per process. The fixed safety test is separate from the decision endpoint.

### Optional monitoring

Run `make monitor` from the repository root with Docker Compose and OpenSSL installed. This starts the playground with Prometheus and a local, anonymous viewer in [Grafana](http://127.0.0.1:3030/d/financeflow/investigation). Run several cases and a safety test. Wait for two five-second scrapes. To stop the dedicated stack, run the following command.

```sh
GRAFANA_PASSWORD=unused docker compose -f compose.playground.yaml -f compose.monitoring.yaml down
```

![Grafana with synthetic investigation metrics](monitoring.png)

The counters reset on restart. A retry means a retry recommendation. The node timing graph shows cumulative means. The `/run` stream accepts W3C trace context, creates OpenTelemetry spans and returns a trace ID for log correlation. Inference sends trace context to the local HTTP endpoint. Span timings stay in process. There is no remote collector. PostgreSQL health belongs to the separate operator checks in [the pilot](pilot.md).
