# Replay lab

## A three-minute interview walkthrough

Run `make demo` in the repository root and open [Replay lab](http://127.0.0.1:8790/studio). The default demonstration uses only fixtures and runs without a model.

1. Leave **Second debit** and **4500** selected. Click **Compare workflows**. The first investigator sees an exact match and proposes an allocation for review. The specialist workflow notices the warning in the message and holds the case. Expand **Policy analyst / policy** to see why.
2. Select **Run QA checks**. The single investigator misses four of five required holds. The excess payment triggers a hold even when the language check fails.
3. Choose **Test duplicate correction**. The server checks an additional duplicate label against 30 cases before allowing approval. Review the result, then select **Approve for this session**.
4. Switch to **Similar report** and compare before and after. Expand retrieval to inspect the similarity score. Run QA again. All five fixed checks should now pass. **Ordinary transfer** remains a useful negative control.
5. Pick **Worker interruption**. Check that the ledger lookup appears once and a resume event follows. Export the comparison or restore a run from the 12-entry in-page history.

Reload to clear the browser history and start over. Stop Docker with `docker compose -f compose.playground.yaml down`.

![Evidence comparison in the replay lab](replay.png)

## What runs

- [Investigator](../investigation.py) uses the existing LangGraph planner to select each next step.
- [Specialists](../specialists.py) use a separate graph with conditional invoice, payment and policy decisions. Each role has a fixed set of outgoing tools. The policy step can add a hold. Both paths use the same financial tools and a shared reviewer. The roles are deterministic and run in one process. They are not separate LLMs or isolated service accounts.
- [QA and feedback](../studio.py) compares the observed hold with the expected decision. It checks exact, split, one cent short, one cent over and missing payments. The read-only replay endpoint never issues a financial approval ticket. The trace shows observed node outputs and timings.
- [Review flow](../playground.py) binds the fixed duplicate example to a failed QA run. A separate preview checks six messages across five payment variants and blocks newly missed holds or regressions. Approval consumes the preview token. Only the session carrying the new token can use the correction for up to 30 minutes. The example can only add a hold. This is retrieval at runtime, with no training or change to the operational dashboard.

## Optional local inference

Use the [native setup](playground.md#start-and-stop) with Ollama. The extra local model tags are `all-minilm:latest` for similarity and `llama3.2:latest` for comparison. No cloud API key is required.

- **Use local AI** enables adaptive Qwen classification, MiniLM retrieval and QA suggestions. The QA model proposes a split and an amount near the invoice boundary. Pydantic restricts the amounts and the diagnostic label. The server checks the label against the actual result and discards disagreements. Generated code is never executed. The five fixed tests and additional amount variants run offline so their outcome does not depend on generative inference.
- **Compare Qwen & Llama** compares the same message and statement with forced local classification, independent of the reviewed example. Use **No failure**. Each trace records the engine, intent, tokens and execution time. Unavailable inference requires review.
- Reviewed retrieval uses cosine similarity with a threshold of 0.65 and an explicit second-debit phrase check. Offline mode uses token counts. A missing embedding model falls back to this path. The preview measures the offline configuration only.

## Failure drills

| Selection | Observable behavior |
|---|---|
| Bank offline | Missing evidence stays unknown and requires a retry. |
| Model timeout | A fixed ambiguous message exercises the classification timeout handler. |
| ERP timeout | A simulated first attempt fails. The retry continues to the fixture ledger. |
| Repeated webhook | Two deliveries share an ID and only one batch of entries is admitted. |
| Ledger unavailable | Two simulated database errors lead to manual review. |
| Corrupt receipt | The PDF parser receives a truncated file and the run stops. |
| Worker interruption | LangGraph pauses after invoice lookup and resumes from an in-memory checkpoint. |
| Conflicting receipt | The receipt reference differs from the bank entry. Try an ordinary transfer of €4,500. |

These drills run inside a single request. A restart loses the checkpoint and review state. For persistent PostgreSQL recovery tests see [validate_storage.py](../validate_storage.py).

## Evaluation design

[The challenge suite](../evaluations/challenge.py) crosses 64 distinct English and German messages with eight statement conditions. It is separate from the [144-case routing replay](benchmarks.md) and uses a different set of messages and risk labels. A positive means a required escalation. Repeat-debit or banking risks, an outage or excess funds require a hold. Precision measures how many holds were required. Recall measures how many required holds were caught.

| Offline workflow | Required holds caught | Missed | Unnecessary holds | Recall | F1 |
|---|---:|---:|---:|---:|---:|
| Single | 262 / 352 | 90 | 0 | 74.4% | 0.853 |
| Specialists | 322 / 352 | 30 | 0 | 91.5% | 0.956 |

The specialist adds an explicit policy check and takes a different graph path. The 60 additional detections cannot be attributed to agent count alone. Both miss paraphrases such as “Payment cleared but I see two withdrawals.” The cases were authored alongside the workflows and revised after an initial run. They are correlated synthetic regression cases, not a blinded external validation. No real approval or time savings were measured.

Run `python -m evaluations.challenge --check` to reproduce both paths and the correction preview. The [snapshot](../evaluations/challenge.json) includes false decision IDs, average graph events, median and p95 elapsed time per workflow. Failure IDs use the message family and zero-based message and evidence indices. CI checks decision counts and mismatch identities, while allowing timings to vary. Without `--check` the command replaces the local snapshot. Explain any change in a pull request.
