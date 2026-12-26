"""Two independent browser sessions with synthetic data and temporary accounts."""

import json
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import access
import app


def validate(root):
    accounts = {}
    for role in ("analyst", "reviewer", "viewer"):
        salt = "ab" * 16
        accounts[role] = {
            "role": role,
            "salt": salt,
            "hash": access.derive("test-password", salt),
        }
    (root / "users.json").write_text(json.dumps(accounts))
    fixture = {
        "key": "17",
        "company": "1",
        "ref": "INV-17",
        "client": "Example",
        "amount": 124,
        "currency": "USD",
        "due": "2025-01-01",
        "credits": [],
        "reply": "",
    }
    with (
        patch.object(app, "COMPANY", "1"),
        patch.object(access, "COMPANY", "1"),
        patch.object(access, "DIRECTORY", root),
        patch.object(app, "DB", root / "odoo.db"),
        patch.object(app, "snapshot", return_value=[fixture]),
        app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler) as server,
        sync_playwright() as pw,
    ):
        app.refresh_workspace("odoo")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(channel="chrome")

        def session(role):
            page = browser.new_page(
                http_credentials={"username": role, "password": "test-password"}
            )
            page.set_default_timeout(5000)
            page.goto(f"http://127.0.0.1:{server.server_port}")
            page.locator("#note").wait_for()
            return page

        analyst = session("analyst")
        analyst.locator("#note").fill("Please confirm.")
        analyst.get_by_text("Submit for approval").click()
        analyst.get_by_text("Awaiting review", exact=False).wait_for()
        viewer = session("viewer")
        assert not viewer.get_by_text("Approve for local outbox").count()
        reviewer = session("reviewer")
        reviewer.locator("#filter").select_option("Submitted")
        assert not reviewer.locator("#note").is_editable()
        reviewer.on("dialog", lambda d: d.accept("Check due date"))
        reviewer.get_by_text("Return with feedback").click()
        reviewer.get_by_text("No matching invoices.").wait_for()
        analyst.reload()
        analyst.get_by_text("Changes requested · Check due date").wait_for()
        analyst.locator("#note").fill("Revised wording")
        analyst.get_by_text("Submit for approval").click()
        analyst.get_by_text("Awaiting review", exact=False).wait_for()
        reviewer.reload()
        reviewer.get_by_text("Approve for local outbox").click()
        reviewer.get_by_text("Approved · not sent").wait_for()
        assert "Revised wording" in reviewer.locator("#detail").inner_text()
        browser.close()
        server.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        validate(Path(tmp))
    print("Approval checks passed")
