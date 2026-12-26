import json
import os
import sqlite3
import unittest

import app


class Flow(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("create table cases(id text primary key,body text)")
        app.seed(self.db)
        self.rows = [
            json.loads(v) for (v,) in self.db.execute("select body from cases")
        ]

    def test_routes(self):
        for r, tool, status in zip(
            self.rows,
            ["", "lookup_payment", "review_dispute", "track_promise", "lookup_payment"],
            ["Draft", "Review", "Dispute", "Promise", "Match"],
        ):
            self.assertEqual(app.investigate(r, lambda _: tool)[0], status)

    def test_outage(self):
        self.assertEqual(app.investigate(self.rows[1], lambda _: 1 / 0)[0], "Review")

    def test_isolation(self):
        self.assertEqual(
            app.investigate(
                dict(self.rows[-1], source="odoo"), lambda _: "lookup_payment"
            )[0],
            "Review",
        )

    def test_approval(self):
        a = dict(id="demo101", action="approve", version=0)
        with self.assertRaises(ValueError):
            app.action(self.db, a)
        app.action(self.db, dict(a, action="run", reply=""))
        with self.assertRaises(ValueError):
            app.action(self.db, a)
        app.action(self.db, dict(a, version=1))
        with self.assertRaises(ValueError):
            app.action(self.db, dict(a, version=2))

    @unittest.skipUnless(os.getenv("LIVE"), "requires Ollama")
    def test_model(self):
        for r, status in zip(self.rows[1:], ["Review", "Dispute", "Promise", "Match"]):
            with self.subTest(invoice=r["ref"]):
                self.assertEqual(app.investigate(r)[0], status)
