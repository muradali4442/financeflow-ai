# Evaluation report

The test set contains five unique fictional emails and ten variations of their financial evidence. The two paths use the same graph. A passing workflow must select the expected outcome, invoke a required tool and finish at the review gate. Model-mode passes also require a successful model call. Intent accuracy is scored independently on the five distinct messages.

| Recorded run | Correct intents | Workflow checks | Runs with a replan | Median elapsed | Slowest |
|---|---:|---:|---:|---:|---:|
| [Offline rules](benchmark-rules.json) | 5/5 | 15/15 | 11/15 | 2.41 ms | 5.69 ms |
| [Qwen 2.5 1.5B via Ollama](benchmark-ollama.json) | 4/5 | 15/15 | 13/15 | 2,298 ms | 3,295 ms |

These are single local runs on Apple Silicon with Python 3.10. Timings cover graph iteration including the local model call. They exclude browser rendering, HTTP transport to the lab and human review. Replans count runs where the planner requested additional evidence or another calculation after inspecting the bank feed. Tool order can differ between modes.

## A case the model got wrong

Qwen called the damaged-goods email a payment. The customer claimed a transfer of €12,450 against a €12,800 invoice. The graph still checked the delivery report, found an unresolved damage claim and proposed billing review. A reviewer could see both the mistaken classification and the evidence.

The [first prompt](benchmark-baseline.json) got three of five intents right. It missed both the duplicate payment and the deduction. Adding short examples of exceptions corrected the duplicate in the recorded rerun. The earlier workflow also grouped shortfalls under disputes. Only compare the intent scores across these two prompt iterations.

These examples informed development. They are too small and too familiar to estimate generalization. The rules path handles every example and is faster here. Whether a local model helps with less predictable customer language remains an open question. The next evaluation would use independently labelled, de-identified, held-out messages, split by customer, with separate measures for missed disputes and incorrect payment proposals.

## Reproduce

With the [lab dependencies](playground.md) installed, use the commands below. The second benchmark requires a running local model. The JSON reports include each input, selected tools, expected outcome, observed outcome and elapsed time. Model versions and warm-up state affect results.

```sh
python benchmark.py --output local-rules.json
python benchmark.py --ollama --output local-model.json
python -m unittest -v test_playground
```

The benchmark exits nonzero for a failed workflow check. A separate intent mismatch is visible in the report. The test suite also checks unavailable inference, a deliberately wrong intent, request validation, scoped access, decision expiry and replay protection. GitHub Actions exercises the offline path and Docker browser smoke test. Local Ollama is evaluated separately.
