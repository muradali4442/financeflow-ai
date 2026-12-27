"""One inference per message, replayed against independent evidence variants."""

import argparse
import json
import statistics
from pathlib import Path
from unittest.mock import patch

import investigation as lab

MESSAGES = {
    "payment": [
        "I settled this yesterday.",
        "We have paid by wire.",
        "Rechnung bereits bezahlt.",
        "Der Betrag wurde überwiesen.",
        "Can you confirm receipt of our transfer?",
        "Funds sent on Friday.",
    ],
    "duplicate": [
        "We paid twice.",
        "Possible duplicate transfer.",
        "Doppelt bezahlt.",
        "Wir haben zweimal überwiesen.",
        "Check for a double payment.",
        "Did you receive two identical transfers?",
    ],
    "dispute": [
        "The goods were damaged.",
        "We deducted a credit.",
        "Lieferung beschädigt.",
        "Artikel defekt.",
        "We dispute this charge.",
        "Reklamation wegen Fehlmenge.",
    ],
    "unrelated": [
        "Subscribe to our updates.",
        "Newsletter anbei.",
        "Please unsubscribe me.",
        "Is there a job opening?",
        "Bewerbung im Anhang.",
        "What are your opening hours?",
    ],
}
# Entries, expected payment result, required evidence tool.
VARIANTS = [
    ([4500], "Exact", "bank"),
    ([2000, 2500], "Split", "combine"),
    ([4499.99], "Shortfall", "delivery"),
    ([4500.01], "Excess", "bank"),
    ([], "Missing", "request"),
    (None, "Retry", "request"),
]
ROOT = Path(__file__).parent


def evaluate(model, port):
    errors = []
    calls = []
    passed = tools = correct = 0
    for target, messages in MESSAGES.items():
        for number, message in enumerate(messages):
            text = "INV-1042. " + message
            call = (
                lab.infer(text, model, port) if model else dict(intent=lab.rules(text))
            )
            calls.append(call)
            correct += call["intent"] == target
            for payments, base, required in VARIANTS:
                state = lab.inputs("split", payments, base == "Retry", bool(model))
                state["case"] = dict(state["case"], reply=text)
                expected = base
                if target == "unrelated":
                    expected = "Manual"
                elif base not in ("Missing", "Retry"):
                    if target == "duplicate":
                        expected = "Excess"
                    if target == "dispute" and base != "Excess":
                        expected = "Dispute"
                with patch.object(lab, "classify", return_value=call["intent"]):
                    trace = list(lab.run(state))
                result = trace[-1]
                path = [e["tool"] for e in trace]
                assert path[-2:] == ["review", "done"] and len(path) <= 21
                assert result["intent"] == call["intent"]
                tool = "delivery" if target == "dispute" else required
                ok = tool in path
                tools += ok
                passed += expected == result["result"]
                if not ok or expected != result["result"] or target != call["intent"]:
                    errors.append(
                        dict(
                            id=f"{target}-{number}-{base}",
                            predicted=call["intent"],
                            expected=expected,
                            actual=result["result"],
                            required=tool,
                            path=path,
                        )
                    )
    return dict(
        engine=model or "Rules",
        prompt=lab.PROMPT_VERSION if model else None,
        messages=len(calls),
        cases=len(calls) * len(VARIANTS),
        intent=correct,
        route=passed,
        tool=tools,
        tokens=sum(c.get("tokens", 0) for c in calls),
        median_ms=statistics.median(c["ms"] for c in calls) if model else None,
        failures=errors,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", action="store_true")
    parser.add_argument("--port", type=int, default=11434)
    args = parser.parse_args()
    for model, file in [(None, "rules")] + (
        [(lab.MODEL, "qwen"), ("llama3.2:latest", "llama")] if args.models else []
    ):
        row = evaluate(model, args.port)
        print(file, {k: v for k, v in row.items() if k != "failures"}, flush=True)
        (ROOT / f"{file}.json").write_text(json.dumps(row, indent=2) + "\n")
