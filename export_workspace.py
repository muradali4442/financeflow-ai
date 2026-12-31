"""Write a standalone public demo using only the two fixed offline fixture runs."""

import asyncio
import json
import sys
from pathlib import Path

import workspace as w


async def snapshot():
    samples = []
    for outage in (False, True):
        state = w.initial(
            w.Goal(
                goal="Check invoices, draft reminders and report for the last 90 days",
                outage=outage,
            ),
            False,
        )
        while state["status"] == "ready":
            await w.advance(state, "advance")
        samples.append(state["memory"])
    return dict(samples=samples, deps=w.DEPS)


if __name__ == "__main__":
    body = Path(__file__).with_name("workspace.html").read_text()
    marker = "/*PUBLIC_DATA*/ null"
    if body.count(marker) != 1:
        raise ValueError("Missing data marker")
    data = json.dumps(asyncio.run(snapshot()), ensure_ascii=False).replace(
        "<", "\\u003c"
    )
    Path(sys.argv[1]).write_text(body.replace(marker, data))
