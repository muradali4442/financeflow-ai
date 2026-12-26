"""Local read-only MCP tools. Demo by default."""

import os
import sqlite3

from mcp.server.fastmcp import FastMCP

from access import COMPANY
from app import DB, analytics, read

server = FastMCP("FinanceFlow")


def rows():
    path = DB.with_name("odoo.db") if os.getenv("FLOW_ODOO") == "1" else DB
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        return read(db)


@server.tool()
def aging_report() -> dict:
    """Return receivable totals and aging bands by currency: 1–7, 8–14, 15–30, 31+ days."""
    return analytics(rows())


@server.tool()
def list_cases(status: str = "") -> list[dict]:
    """List invoice IDs, balances, due dates and statuses, optionally filtered by status."""
    return [
        dict(id=k, **{f: r[f] for f in ("ref", "amount", "currency", "due", "status")})
        for k, r in rows().items()
        if not status or r["status"] == status
    ]


@server.tool()
def case_history(case_id: str) -> list[str]:
    """Look up recorded actions without exposing customer messages."""
    return rows()[case_id]["trace"]


if __name__ == "__main__":
    if COMPANY:
        raise SystemExit("MCP is disabled in company pilot mode.")
    server.run(transport="stdio")
