"""Optional browser regression check. All writes go to a temporary SQLite file."""

import sqlite3
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import app


def validate(tmp):
    app.DB = Path(tmp) / "cases.db"
    with sqlite3.connect(app.DB) as db:
        db.execute("create table cases(id text primary key,body text)")
        app.seed(db)
    app.checked()
    server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page()
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{server.server_port}")
            page.locator("#list button").first.wait_for()
            with patch(
                "assistant.classify", return_value={"task": "summary", "scope": "all"}
            ):
                page.locator("#assistantButton").click()
                page.locator("#goal").fill("Summarize overdue balances over 14 days")
                page.get_by_text("Preview plan", exact=True).click()
                page.get_by_text("Run investigation", exact=True).click()
                page.locator("#result").get_by_text("$4,270.00", exact=True).wait_for()
                assert page.locator("#result [data-jump]").count() == 2
                page.locator("#result [data-jump=demo101]").click()
            page.locator("#reply").fill("Unsent reply")
            page.locator("[data-key=demo102]").click()
            page.locator("[data-key=demo101]").click()
            assert page.locator("#reply").input_value() == "Unsent reply"
            page.locator("#discard").click()
            page.get_by_role("button", name="Analyze invoice", exact=True).click()
            page.locator("#note").fill("Edited reminder")
            page.get_by_text("Approve for local outbox").click()
            page.get_by_text("Return to drafts").click()
            assert page.locator("#note").input_value() == "Edited reminder"
            page.locator("input[type=search]").fill("juniper")
            assert page.locator("#list button").count() == 1
            with page.expect_download() as downloaded:
                page.get_by_text("Export CSV").click()
            csv = downloaded.value.path().read_text()
            assert (
                "Juniper" in csv and "Atlas" not in csv and "Edited reminder" not in csv
            )
            page.locator("input[type=search]").fill("")
            page.locator("#note").fill("Second edit")
            with sqlite3.connect(app.DB) as db:
                app.action(db, dict(id="demo101", action="approve", version=3))
            page.get_by_label("Sync now", exact=True).click()
            page.get_by_text("Case changed.", exact=False).wait_for()
            assert not page.locator("#note").count()
            page.locator("#discard").click()
            for width in [320, 375, 768, 1280]:
                page.set_viewport_size(dict(width=width, height=820))
                assert page.evaluate("document.documentElement.scrollWidth") <= width, (
                    width
                )
            assert "Prepare reminder" in page.locator(".runs").inner_text()
            fixture = dict(
                key="17",
                ref="INV-017",
                client="Test customer",
                email="demo@example.org",
                amount=124,
                currency="USD",
                due="2025-01-01",
                credits=[],
                reply="",
            )
            (Path(tmp) / "token.json").touch()
            with (
                patch.object(app, "snapshot", return_value=[fixture]),
                patch.object(app, "gmail", return_value=object()),
                patch.object(app, "latest", return_value=("m1", "Payment sent")),
                patch.object(
                    app,
                    "investigate",
                    side_effect=lambda r: app.graph.invoke(
                        {"row": r},
                        config={
                            "configurable": {"chooser": lambda _: "lookup_payment"}
                        },
                    )["result"],
                ),
            ):
                page.locator("#source").click()
                page.locator("dialog .entry").filter(has_text="Odoo workspace").click()
                page.locator("[data-key=odoo17]").wait_for()
                assert (
                    page.get_by_text("Open in Odoo").get_attribute("href")
                    == "http://127.0.0.1:8069/odoo/invoicing/17"
                )
                page.locator("#inbox").click()
                page.once("dialog", lambda d: d.accept())
                page.get_by_text("Import Gmail replies", exact=True).click()
                page.locator("#notice").filter(has_text="Imported 1").wait_for()
                page.locator("#inbox").click()
                page.locator("dialog .entry").filter(has_text="Payment sent").click()
                assert page.locator("#reply").input_value() == "Payment sent"
                page.locator("#source").click()
                page.locator("dialog .entry").filter(has_text="Demo workspace").click()
                page.locator("[data-key=demo101]").wait_for()
                assert page.locator("#list button").count() == 5
                assert not page.get_by_text("Open in Odoo").count()
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        validate(tmp)
    print("Browser checks passed")
