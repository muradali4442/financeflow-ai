"""Run against the Python playground or its standalone, exported replay."""

import json

from playwright.sync_api import sync_playwright


def validate(url="http://127.0.0.1:8790/workspace", capture=False):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        p = browser.new_page(viewport=dict(width=1380, height=1080))
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.set_default_timeout(7000)
        p.goto(url)
        p.locator("#step").click()
        p.get_by_text("Next step", exact=True).wait_for()
        p.reload()
        p.locator("#resume").click()
        p.get_by_text("Finish run", exact=True).wait_for()
        p.locator("#run").click()
        p.get_by_text("Approval required", exact=True).wait_for()
        assert "7,055.50" in p.locator("#totals").inner_text()
        if capture:
            p.screenshot(path="docs/workspace.png")
        p.get_by_text("Review drafts", exact=True).click()
        assert p.locator("#body details").count() == 3
        p.get_by_text("Approve simulation", exact=True).click()
        p.get_by_text("Simulated approval", exact=True).wait_for()
        with p.expect_download() as downloaded:
            p.locator("#export").click()
        report = json.loads(downloaded.value.path().read_text())
        assert (
            "token" not in report
            and report["state"]["memory"]["execution"]["external_writes"] == 0
        )
        p.set_viewport_size(dict(width=320, height=900))
        assert p.evaluate("document.documentElement.scrollWidth") <= 320
        p.locator("#outage").check()
        p.locator("#run").click()
        p.get_by_text("Complete", exact=True).wait_for()
        assert "Unknown" in p.locator("#totals").inner_text()
        assert not p.locator("#approval").is_visible()
        p.locator("#outage").uncheck()
        p.get_by_text("Weekly report", exact=True).click()
        p.locator("#run").click()
        p.get_by_text("Complete", exact=True).wait_for()
        assert p.locator("[data-role=draft]").count() == 0
        if p.locator("#team").is_visible():
            p.set_viewport_size(dict(width=1380, height=1080))
            p.locator("#team").check()
            p.locator("#goal").fill(
                "Investigate disputes, draft reminders and report for the last 30 days"
            )
            p.locator("#run").click()
            p.get_by_text("Approval required", exact=True).wait_for()
            assert "INV-1047 dispute" in p.locator("#handoffs").inner_text()
            p.get_by_text("Review drafts", exact=True).click()
            assert p.locator("#body details").count() == 2
            p.once("dialog", lambda d: d.accept())
            p.get_by_text("Approve simulation", exact=True).click()
            p.get_by_text("Simulated approval", exact=True).wait_for()
            p.locator("#event").click()
            p.get_by_text("Event investigation · INV-1047", exact=True).wait_for()
            for _ in range(10):
                p.locator("#resume").click()
                if p.locator("#status").inner_text() == "Complete":
                    break
                p.wait_for_timeout(150)
            p.get_by_text("Complete", exact=True).wait_for()
            assert "INV-1047 pending" in p.locator("#handoffs").inner_text()
        assert not errors, errors
        browser.close()
        print("Workspace passed", url)


if __name__ == "__main__":
    validate()
