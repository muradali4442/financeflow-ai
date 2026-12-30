"""Browser smoke test for a running local or Docker lab."""

from playwright.sync_api import sync_playwright
import json


def validate():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.set_default_timeout(6000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto("http://127.0.0.1:8790/")
        page.wait_for_selector("#run:enabled")
        assert page.input_value("#mode") == "adaptive"
        page.locator("[data-key=unclear]").click()
        page.locator("#run").click()
        page.locator(".verdict").wait_for()
        if page.locator("#mode option").count() == 2:
            page.get_by_text("Human review required", exact=True).wait_for()
            assert page.locator("#review button").count() == 0
        page.select_option("#mode", "rules")
        for width in [320, 768, 1440]:
            page.set_viewport_size(dict(width=width, height=920))
            for name in ("split", "deduction", "receipt", "duplicate", "bundle"):
                page.locator(f"[data-key={name}]").click()
                page.locator("#run").click()
                page.locator(".verdict").wait_for()
                assert page.evaluate("document.documentElement.scrollWidth") <= width
        page.locator("#review .primary").click()
        page.locator(".approved").wait_for()
        with page.expect_download() as downloaded:
            page.locator("#download").click()
        data = json.loads(downloaded.value.path().read_text())
        assert (
            data["decision"]["external_writes"] == 0
            and "ticket" not in data["trace"][-1]
        )
        page.locator("#outage").check()
        assert page.locator("#review button").count() == 0
        page.locator("#run").click()
        page.get_by_text("Retry required", exact=True).wait_for()
        with page.expect_download() as downloaded:
            page.locator("#download").click()
        end = json.loads(downloaded.value.path().read_text())["trace"][-1]
        assert end["received"] is None and end["difference"] is None
        page.locator("[data-key=duplicate]").click()
        page.locator("#payments").fill("875")
        page.locator("#run").click()
        page.get_by_text("Check duplicate claim", exact=True).wait_for()
        page.get_by_text("Totals match", exact=True).wait_for()
        page.goto("http://127.0.0.1:8790/engineering")
        page.locator("tbody tr").nth(2).wait_for()
        page.locator("button").click()
        page.get_by_text("Manual review required", exact=False).wait_for()
        page.goto("http://127.0.0.1:8790/docs")
        page.locator(".opblock").first.wait_for()
        page.goto("http://127.0.0.1:8790/studio")
        for width in [320, 1440]:
            page.set_viewport_size(dict(width=width, height=950))
            page.locator("#run").click()
            page.locator("#results article.pass").wait_for()
            assert page.evaluate("document.documentElement.scrollWidth") <= width
        page.locator("#qa").click()
        page.locator("#preview").click()
        page.locator("#approve").click()
        page.locator("#results").get_by_text(
            "Reviewed investigator", exact=False
        ).wait_for()
        page.select_option("#case", "similar")
        page.locator("#run").click()
        page.locator("#results article.pass").wait_for()
        with page.expect_download() as exported:
            page.locator("#download").click()
        replay = json.loads(exported.value.path().read_text())
        assert not replay["left"]["passed"] and replay["right"]["passed"]
        assert "token" not in replay and "ticket" not in replay["right"]
        page.select_option("#history", "1")
        assert page.input_value("#case") == "debit"
        assert not errors, errors
        browser.close()
    print("Playground browser checks passed")


if __name__ == "__main__":
    validate()
