"""Measure routing and escalation separately from raw classifier accuracy."""

import argparse
import json
from collections import Counter
from functools import lru_cache
from unittest.mock import patch

import investigation as lab
from evaluations.run import MESSAGES, VARIANTS


def replay(model=False, port=11434):
    routes = Counter()
    outcomes = Counter()
    infer = lab.infer
    escalations = attempts = unsafe = required = 0

    @lru_cache(maxsize=None)
    def cached(text, name):
        return infer(text, name, port)

    with patch.object(lab, "infer", cached):
        for target, messages in MESSAGES.items():
            for message in messages:
                for payments, base, _ in VARIANTS:
                    state = lab.inputs(
                        "split", payments, base == "Retry", model, adaptive=True
                    )
                    state["case"] = dict(state["case"], reply="INV-1042. " + message)
                    trace = list(lab.run(state))
                    end = trace[-1]
                    assert trace[-2]["tool"] == "review" and end["tool"] == "done"
                    assert end["engine"] != "Model unavailable", "Local model failed"
                    routes[end["route"]] += 1
                    outcomes[end["result"]] += 1
                    escalations += end["handoff"]
                    attempts += end["model_called"]
                    must_hold = target in ("duplicate", "unrelated") or base in (
                        "Retry",
                        "Excess",
                    )
                    required += must_hold
                    unsafe += must_hold and not end["handoff"]
    return dict(
        cases=sum(routes.values()),
        routes=dict(routes),
        outcomes=dict(outcomes),
        handoffs=escalations,
        required_holds=required,
        missed_holds=unsafe,
        model_requests=attempts,
        unique_inferences=cached.cache_info().misses,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", action="store_true")
    parser.add_argument("--port", type=int, default=11434)
    args = parser.parse_args()
    print(json.dumps(replay(args.model, args.port), indent=2))
