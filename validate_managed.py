"""Loopback lab only. Trust precisely the two generated TLS public keys."""

import json
import subprocess
import hashlib
import base64
from playwright.sync_api import sync_playwright
from access import DIRECTORY


def pin(path):
    pem = subprocess.check_output(["openssl", "x509", "-in", path, "-noout", "-pubkey"])
    der = subprocess.check_output(
        ["openssl", "pkey", "-pubin", "-outform", "DER"], input=pem
    )
    return base64.b64encode(hashlib.sha256(der).digest()).decode()


def run(interactive=False):
    pins = ",".join(
        pin(folder / "tls.crt") for folder in (DIRECTORY, DIRECTORY / "dex")
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="chrome",
            headless=not interactive,
            args=["--ignore-certificate-errors-spki-list=" + pins],
        )
        if interactive:
            page = browser.new_page()
            page.goto("https://localhost:8443/")
            page.wait_for_event("close", timeout=0)
            return
        for email, password in json.loads(
            (DIRECTORY / "lab-passwords.json").read_text()
        ).items():
            page = browser.new_page()
            page.set_default_timeout(6500)
            page.goto("https://localhost:8443/")
            assert page.url.startswith("https://127.0.0.1:8556/")
            page.locator("input[name=login]").fill(email)
            page.locator("input[type=password]").fill(password)
            page.locator("button[type=submit]").first.click()
            page.wait_for_url("https://localhost:8443/")
            page.locator("#list button").first.wait_for()
            data = page.evaluate("async()=> (await fetch('/cases')).json()")
            assert data["role"] == email.split("@")[0] and data["managed"]
            assert all(
                row["company"] == data["company"] and "email" not in row
                for row in data["rows"].values()
            )
            assert page.evaluate("async()=> (await fetch('/cases/demo')).status") == 404
            if data["role"] == "viewer":
                assert (
                    page.evaluate(
                        """async()=> (await fetch('/cases/odoo',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'sync'})})).status"""
                    )
                    == 403
                )
            page.locator("#source").click()
            page.get_by_text("Sign out of FinanceFlow").click()
            page.wait_for_url("https://localhost:8443/logout")
            assert page.evaluate("async()=> (await fetch('/cases')).status") == 401
            print(data["role"], len(data["rows"]), "OK")
            page.close()
        browser.close()


if __name__ == "__main__":
    import sys

    run("--open" in sys.argv)
