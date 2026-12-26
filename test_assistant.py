import base64
import json
import sqlite3
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import access
import app
import assistant


class Agent(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("create table cases(id text primary key,body text)")
        app.seed(self.db)
        assistant.setup(self.db)
        self.db.commit()
        self.plan = patch(
            "assistant.classify", return_value=dict(task="summary", scope="all")
        )
        self.plan.start()
        self.addCleanup(self.plan.stop)

    def propose(self, goal="Summarize overdue balances", company="demo", selected=None):
        with self.db:
            return assistant.propose(
                self.db,
                dict(goal=goal, company=company, selected=selected),
                "a",
                app.read(self.db),
                "local",
            )

    def run_plan(self, p):
        with self.db:
            return assistant.execute(
                self.db,
                p["id"],
                "a",
                app.read,
                lambda r: app.investigate(r, lambda _: "human_review"),
            )

    def test_scoped_replay(self):
        before = app.read(self.db)
        p = self.propose("Summarize invoices over 12 days overdue")
        result = self.run_plan(p)
        self.assertEqual(result["totals"], {"USD": "4270"})
        self.assertEqual(result, self.run_plan(p))
        self.assertEqual(before, app.read(self.db))
        with self.assertRaises(assistant.PlanError):
            assistant.get(self.db, p["id"], "other")

    def test_changed_balance(self):
        p = self.propose()
        with self.db:
            app.action(self.db, dict(id="demo101", version=0, reply="", action="run"))
        with self.assertRaises(assistant.PlanError):
            self.run_plan(p)

    def test_selected(self):
        p = self.propose("Investigate this invoice", selected="demo101")
        report = self.run_plan(p)
        self.assertEqual(len(report["results"]), 1)
        self.assertIn("Juniper", report["results"][0]["draft"])

    def test_currency_and_company(self):
        with self.db:
            for index, r in enumerate(app.read(self.db).values()):
                app.save(
                    self.db,
                    "demo" + r["key"],
                    dict(
                        r,
                        company="1" if index < 2 else "2",
                        currency="EUR" if index else "USD",
                    ),
                    "test",
                )
        p = self.propose(company="1")
        self.assertEqual(self.run_plan(p)["totals"], {"USD": "2450", "EUR": "1820"})
        with self.assertRaises(assistant.PlanError):
            self.propose(company="3")
        with self.assertRaises(assistant.PlanError):
            self.propose("Investigate this invoice", "1", "demo105")

    def test_no_writes(self):
        for goal in [
            "send payment reminders",
            "delete all invoices",
            "approve refunds",
        ]:
            with self.assertRaises(assistant.PlanError):
                self.propose(goal)

    def test_offline(self):
        with patch("assistant.classify", side_effect=TimeoutError):
            p = self.propose("Draft reminders for unanswered invoices")
            self.assertEqual(p["planner"], "Rule fallback")
            self.assertEqual(len(self.run_plan(p)["results"]), 1)

    def test_expiry(self):
        p = self.propose()
        later = assistant.now() + assistant.timedelta(minutes=11)
        with (
            patch("assistant.now", return_value=later),
            self.assertRaises(assistant.PlanError),
        ):
            self.run_plan(p)


class Pilot(unittest.TestCase):
    def test_http_permissions(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            salt = "11" * 16
            digest = access.derive("test-password", salt)
            (root / "users.json").write_text(
                json.dumps(
                    {
                        role: dict(salt=salt, hash=digest, role=role)
                        for role in access.ROLES
                    }
                )
            )
            fixture = dict(
                key="17",
                company="1",
                ref="INV-17",
                client="Example",
                amount=124,
                currency="USD",
                due="2025-01-01",
                credits=[],
                reply="",
            )
            with (
                patch.object(app, "COMPANY", "1"),
                patch.object(access, "COMPANY", "1"),
                patch.object(access, "DIRECTORY", root),
                patch.object(app, "DB", root / "odoo.db"),
                patch.object(app, "health", {}),
                patch.object(app, "snapshot", return_value=[fixture]),
            ):
                app.refresh_workspace("odoo")
                server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
                threading.Thread(target=server.serve_forever, daemon=True).start()

                def call(role=None, path="/cases", data=None, origin=None):
                    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                    headers = {"Content-Type": "application/json"}
                    if role:
                        headers["Authorization"] = (
                            "Basic "
                            + base64.b64encode(
                                (role + ":test-password").encode()
                            ).decode()
                        )
                    if origin:
                        headers["Origin"] = origin
                    conn.request(
                        "POST" if data else "GET",
                        path,
                        json.dumps(data) if data else None,
                        headers,
                    )
                    resp = conn.getresponse()
                    resp.read()
                    conn.close()
                    return resp.status

                try:
                    self.assertEqual(call(), 401)
                    self.assertEqual(call("viewer"), 200)
                    self.assertEqual(call("viewer", "/cases/demo"), 403)
                    self.assertEqual(call("viewer", data={"action": "sync"}), 403)
                    self.assertEqual(call("analyst", data={"action": "gmail"}), 403)
                    self.assertEqual(
                        call(
                            "analyst",
                            data={"action": "sync"},
                            origin="https://example.org",
                        ),
                        403,
                    )
                    approve = dict(action="approve", id="odoo17", version=1)
                    self.assertEqual(call("analyst", data=approve), 403)
                    self.assertEqual(call("reviewer", data=approve), 409)
                    submit = dict(approve, action="submit", note="Please confirm")
                    self.assertEqual(call("reviewer", data=submit), 403)
                    self.assertEqual(call("analyst", data=submit), 200)
                    approve["version"] = 2
                    self.assertEqual(
                        call("reviewer", data=dict(approve, note="Changed")), 409
                    )
                    self.assertEqual(
                        call(
                            "reviewer",
                            data=dict(approve, action="return", reason="Check date"),
                        ),
                        200,
                    )
                    self.assertEqual(call("analyst", data=dict(submit, version=3)), 200)
                    approve["version"] = 4
                    self.assertEqual(call("reviewer", data=approve), 200)
                    self.assertEqual(call("reviewer", data=approve), 409)
                    with sqlite3.connect(app.DB) as db:
                        self.assertEqual(
                            db.execute("select actor,action from audit").fetchall(),
                            [
                                ("analyst", "submit"),
                                ("reviewer", "return"),
                                ("analyst", "submit"),
                                ("reviewer", "approve"),
                            ],
                        )
                    with patch.object(
                        app, "snapshot", return_value=[dict(fixture, company="2")]
                    ):
                        with self.assertRaises(ValueError):
                            app.refresh_workspace("odoo")
                        with self.assertRaises(assistant.PlanError):
                            app.agent_request("odoo", {"action": "propose"}, "analyst")
                finally:
                    server.shutdown()
                    server.server_close()
