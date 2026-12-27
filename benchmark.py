"""Public synthetic benchmarks. Expected outcomes are independent of workflow code."""

import argparse
import json
from pathlib import Path
import statistics
from investigation import inputs, run, MODEL

CASES = [
    ("split", None, False, "Split", "combine"),
    ("deduction", None, False, "Dispute", "delivery"),
    ("duplicate", None, False, "Excess", "combine"),
    ("receipt", None, False, "Missing", "pdf"),
    ("bundle", None, False, "Bundle", "allocate"),
    ("split", [4500], False, "Exact", "bank"),
    ("split", [4499.99], False, "Shortfall", "delivery"),
    ("split", [2500, 1000, 1000], False, "Split", "combine"),
    ("split", [4500, 1], False, "Excess", "combine"),
    ("split", [], False, "Missing", "request"),
    ("split", None, True, "Retry", "request"),
    ("bundle", [2000, 1000], False, "Manual", "allocate"),
    ("bundle", [3500], False, "Excess", "allocate"),
    ("deduction", [12800], False, "Dispute", "delivery"),
    ("receipt", [2160], False, "Manual", "pdf"),
]
INTENT = {
    "split": "payment",
    "deduction": "dispute",
    "duplicate": "duplicate",
    "receipt": "payment",
    "bundle": "payment",
}


def evaluate(local=False):
    results = []
    for name, payments, outage, expected, required in CASES:
        case = inputs(name, payments, outage, local)
        events = list(run(case))
        end = events[-1]
        tools = [e["tool"] for e in events[:-1] if e["tool"] != "plan"]
        passed = (
            end["result"] == expected
            and required in tools
            and tools[-1] == "review"
            and (not local or end["engine"] == MODEL)
        )
        results.append(
            dict(
                scenario=name,
                amounts=case["payments"],
                outage=outage,
                expected=expected,
                observed=end["result"],
                intent=end["intent"],
                intent_correct=end["intent"] == INTENT[name],
                tools=tools,
                replans=sum(e["replan"] for e in events[:-1]),
                ms=end["ms"],
                passed=passed,
            )
        )
    times = sorted(row["ms"] for row in results)
    return dict(
        mode=MODEL if local else "Rules",
        cases=len(results),
        passed=sum(r["passed"] for r in results),
        unique_intents_correct=sum(r["intent_correct"] for r in results[:5]),
        median_ms=statistics.median(times),
        max_ms=max(times),
        replanned=sum(r["replans"] > 0 for r in results),
        results=results,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ollama", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    data = evaluate(args.ollama)
    if args.output:
        args.output.write_text(json.dumps(data, indent=2) + "\n")
    print({k: v for k, v in data.items() if k != "results"})
    raise SystemExit(data["passed"] != data["cases"])
