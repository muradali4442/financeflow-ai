"""Operations browser test with isolated synthetic invoices and no external side effects."""

import tempfile
import threading
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright
import app


def validate(tmp):
    app.DB = Path(tmp) / "cases.db"
    app.refresh_workspace("demo")
    with (
        app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler) as server,
        sync_playwright() as pw,
    ):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1280, "height": 920})
        page.set_default_timeout(4500)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"http://127.0.0.1:{server.server_port}")

        def tab(name):
            page.locator("#views button").filter(has_text=name).click()

        def click(text):
            page.get_by_text(text, exact=True).first.click()

        for width in [320, 1280]:
            page.set_viewport_size(dict(width=width, height=920))
            for name in [
                "Overview",
                "Approvals",
                "Reconciliation",
                "Customers",
                "Analytics",
                "Activity",
                "Settings",
                "Invoices",
            ]:
                tab(name)
                assert page.evaluate("document.documentElement.scrollWidth") <= width, (
                    name,
                    width,
                )
        click("Analyze invoice")
        click("Deutsch")
        page.wait_for_function(
            "document.querySelector('#note')?.value.includes('Guten Tag')"
        )
        tab("Customers")
        page.get_by_label("New note").fill("Email preferred")
        click("Save note")
        page.get_by_text("Email preferred").wait_for()
        with patch(
            "knowledge.answer",
            return_value=dict(
                choice=1,
                engine="fixture",
                sources=[dict(title="Policy test", text="Hold for review")],
            ),
        ):
            page.locator("#desk input[name=question]").fill("Verify")
            click("Find guidance")
            page.get_by_text("Hold for review").wait_for()
        tab("Reconciliation")
        with page.expect_download() as download:
            click("Download demo CSV")
        page.locator("#bankFile").set_input_files(download.value.path())
        click("Import & check")
        page.get_by_text("Partial", exact=True).wait_for()
        page.get_by_text("Exact", exact=True).wait_for()
        page.locator("input[name=comment]").first.fill("Checked statement")
        click("Accept locally")
        page.get_by_text("Checked statement", exact=False).wait_for()
        tab("Overview")
        assert "Verify incoming payment" in page.locator("#desk").inner_text()
        tab("Analytics")
        assert "3 fallback" in page.locator("#desk").inner_text()
        tab("Activity")
        assert "statement" in page.locator("#desk").inner_text()
        assert not errors, errors
        browser.close()
        server.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        validate(tmp)
    print("Operations browser checks passed")
