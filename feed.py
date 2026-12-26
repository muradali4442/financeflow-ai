"""One-way company export. Only the publisher needs development Docker access."""

import json
import os
import tempfile
import time
from pathlib import Path
from access import COMPANY, DIRECTORY

FIELDS = {
    "key",
    "company",
    "ref",
    "client",
    "amount",
    "currency",
    "due",
    "reply",
    "credits",
}


def validate(data, company):
    if (
        not company
        or data["company"] != company
        or not 0 <= time.time() - data["created"] < 150
    ):
        raise ValueError("Stale or incorrectly scoped feed")
    rows = data["rows"]
    if (
        not isinstance(rows, list)
        or any(
            set(row) - {"partner"} != FIELDS
            or row["company"] != company
            or not row["key"].isdigit()
            or row["reply"] != ""
            for row in rows
        )
        or len({r["key"] for r in rows}) != len(rows)
    ):
        raise ValueError("Invalid invoice feed")
    return rows


def load():
    return validate(json.loads((DIRECTORY / "feed.json").read_text()), COMPANY)


def publish():
    from odoo import development_snapshot

    if not COMPANY or os.getenv("FLOW_FEED"):
        raise ValueError("Set only FLOW_COMPANY_ID for the publisher")
    rows = [{k: r[k] for k in FIELDS | {"partner"}} for r in development_snapshot()]
    data = dict(company=COMPANY, created=time.time(), rows=rows)
    validate(data, COMPANY)
    with tempfile.NamedTemporaryFile(mode="w", dir=DIRECTORY, delete=False) as f:
        json.dump(data, f)
    Path(f.name).replace(DIRECTORY / "feed.json")


if __name__ == "__main__":
    import sys

    while True:
        publish()
        if "--watch" not in sys.argv:
            break
        time.sleep(60)
