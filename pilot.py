"""Checked launch and machine-readable monitoring for the local pilot."""

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

import app
import jobs
import storage
from access import COMPANY, DIRECTORY, ROLES


def check_profile(root):
    for name in ("users.json", "postgres.json"):
        path = root / name
        if path.is_symlink() or path.stat().st_mode & 0o077:
            raise ValueError(f"Restrict {name} to the operator")
    users = json.loads((root / "users.json").read_text())
    roles = {record["role"] for record in users.values()}
    if not {"analyst", "reviewer"} <= roles <= set(ROLES):
        raise ValueError("Check analyst and reviewer accounts")
    if not (root / "postgres.active").is_file():
        raise ValueError("Activate PostgreSQL first")


def status():
    with storage.pg(DIRECTORY, "odoo") as conn:
        result = jobs.metrics(conn)
    checked = result["checked"]
    age = (
        (datetime.now().astimezone() - datetime.fromisoformat(checked)).total_seconds()
        if checked
        else None
    )
    result.update(
        seconds_since_sync=round(age) if age is not None else None,
        healthy=bool(
            result["online"]
            and not result["failed"]
            and age is not None
            and 0 <= age < 180
        ),
    )
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["start", "check", "status"])
    command = parser.parse_args().command
    if command == "status":
        report = status()
        print(json.dumps(report))
        return 0 if report["healthy"] else 1
    if not COMPANY:
        parser.error("Set FLOW_COMPANY_ID. Development mode is disabled here.")
    check_profile(DIRECTORY)
    status()
    with urllib.request.urlopen(
        "http://127.0.0.1:11434/api/tags", timeout=5
    ) as response:
        if app.MODEL not in {m["name"] for m in json.load(response)["models"]}:
            raise ValueError("Configured local model unavailable")
    if any(row.get("company") != COMPANY for row in app.snapshot()):
        raise ValueError("Unexpected Odoo company")
    if command == "start":
        os.execv(
            sys.executable,
            [sys.executable, str(Path(__file__).with_name("app.py")), "--odoo"],
        )
    print("Pilot dependencies available")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(
            json.dumps(
                {
                    "healthy": False,
                    "error": type(exc).__name__,
                    "detail": str(exc)
                    if type(exc) is ValueError
                    else "Check profile and local services",
                }
            )
        )
        sys.exit(2)
