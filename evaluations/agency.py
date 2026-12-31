"""Small paired scenario check. Run with --model for local Qwen."""

import asyncio
import sys
import time

from workspace import Goal, advance, initial


async def run(model):
    for name in ["baseline", "team"] + (["qwen"] if model else []):
        for days, outage in [(7, False), (30, False), (30, True)]:
            start = time.monotonic()
            s = await asyncio.to_thread(
                initial,
                Goal(
                    goal=f"Investigate disputes, draft reminders and report for the last {days} days",
                    team=name != "baseline",
                    local=name == "qwen",
                    outage=outage,
                ),
                model,
            )
            while s["status"] == "ready":
                await advance(s, "advance")
            expected = (
                set()
                if outage
                else {"INV-1046"}
                if days == 7
                else {"INV-1046", "INV-1048"}
            )
            actual = set(s["memory"]["draft"])
            trace = s.get("trace", [])
            print(
                name,
                days,
                "outage" if outage else "online",
                "extra",
                sorted(actual - expected),
                "missed",
                sorted(expected - actual),
                "ms",
                round(1000 * (time.monotonic() - start)),
                "tokens",
                sum(t.get("tokens", 0) for t in trace),
                [t["action"] for t in trace],
                flush=True,
            )
            if (name != "baseline" and actual != expected) or s.get("degraded"):
                raise RuntimeError("Scenario failed or model unavailable")


if __name__ == "__main__":
    asyncio.run(run("--model" in sys.argv))
