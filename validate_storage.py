"""Integration suite. Requires an empty PostgreSQL database named flow_queue_test."""

import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import app
import assistant
import jobs
import storage


class StorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cfg = json.loads(os.environ["FLOW_TEST_CONFIG"])
        assert cfg["dbname"] == "flow_queue_test" and not storage.COMPANY
        storage.private_write(cls.root / "postgres.json", json.dumps(cfg))
        with sqlite3.connect(cls.root / "cases.db") as db:
            db.execute("create table cases(id text primary key,body text)")
            app.seed(db)
            assistant.setup(db)
        storage.migrate(cls.root)
        storage.private_write(cls.root / "postgres.active", "1")
        for p in (
            patch.object(app, "DB", cls.root / "cases.db"),
            patch.object(app, "health", {}),
            patch.object(jobs, "DIRECTORY", cls.root),
        ):
            p.start()
            cls.addClassCleanup(p.stop)

    def setUp(self):
        with storage.pg(self.root, "demo") as conn:
            conn.execute("TRUNCATE jobs,investigations,audit,cases,operations")
        app.refresh_workspace("demo")

    def test_roundtrip(self):
        app.payload("demo", dict(action="run", id="demo101", version=0, reply=""))
        storage.export(self.root, self.root / "backup")
        with sqlite3.connect(self.root / "backup/cases.db") as db:
            self.assertEqual(app.read(db), app.payload("demo", {})["rows"])
            self.assertEqual(db.execute("select count(*) from audit").fetchone()[0], 1)
        with storage.pg(self.root, "odoo") as conn:
            self.assertEqual(storage.records(conn, "cases"), [])

    def queue(self):
        with patch(
            "assistant.classify", return_value=dict(task="summary", scope="all")
        ):
            plan = app.agent_request(
                "demo",
                dict(
                    action="propose", company="demo", goal="Summarize overdue balances"
                ),
                "analyst",
            )
        cmd = dict(action="execute", id=plan["id"])
        first = app.agent_request("demo", cmd, "analyst")
        self.assertEqual(first, app.agent_request("demo", cmd, "analyst"))
        return plan["id"]

    def test_lease_recovery(self):
        key = self.queue()
        with storage.pg(self.root, "demo") as conn:
            abandoned = jobs.claim(conn)
        with storage.pg(self.root, "demo") as conn:
            self.assertIsNone(jobs.claim(conn))
            conn.execute("UPDATE jobs SET lease=now()-interval '1 minute'")
        jobs.once("demo")
        with storage.pg(self.root, "demo") as conn:
            self.assertEqual(jobs.finish(conn, abandoned), 0)
            info = jobs.metrics(conn)
            self.assertEqual((info["completed"], info["retried"]), (1, 1))
            self.assertIsNotNone(info["seconds"])
            status = jobs.status(conn, "analyst", key)
            self.assertEqual((status["state"], status["attempts"]), ("done", 2))
        result = app.agent_request("demo", dict(action="report", id=key), "analyst")
        self.assertEqual(result["totals"], {"USD": "9080"})
        self.assertEqual(
            app.agent_request("demo", dict(action="execute", id=key), "analyst"), result
        )

    def test_concurrent_claim(self):
        self.queue()
        barrier = Barrier(2)

        def take(_):
            with storage.pg(self.root, "demo") as conn:
                barrier.wait(timeout=5)
                return jobs.claim(conn)

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(bool(x) for x in pool.map(take, range(2))), 1)

    def test_budgeted_retries(self):
        key = self.queue()
        for attempt in range(3):
            with storage.pg(self.root, "demo") as conn:
                conn.execute("UPDATE jobs SET available=now()")
            with patch("jobs.perform", side_effect=TimeoutError):
                jobs.once("demo")
            with storage.pg(self.root, "demo") as conn:
                self.assertEqual(
                    jobs.status(conn, "analyst", key)["state"],
                    "failed" if attempt == 2 else "queued",
                )
                self.assertIsNone(jobs.claim(conn))

    def test_stale_plan(self):
        key = self.queue()
        app.payload("demo", dict(action="run", id="demo101", version=0, reply=""))
        jobs.once("demo")
        with storage.pg(self.root, "demo") as conn:
            self.assertEqual(jobs.status(conn, "analyst", key)["state"], "failed")

    def test_policy_rank(self):
        import knowledge

        with (
            storage.pg(self.root, "demo") as conn,
            patch("knowledge.embed", side_effect=[[1, 0], [0, 1], [1, 0]]),
        ):
            result, engine = knowledge.rank(
                "test", knowledge.DEFAULTS[:2], storage.Postgres(conn)
            )
            self.assertEqual(result[0], 1)
            if os.getenv("FLOW_EXPECT_VECTOR"):
                self.assertEqual(engine, "pgvector")

    def test_memory_export(self):
        state = app.payload(
            "demo",
            dict(action="memory", id="demo101", revision=0, text="German preferred"),
        )
        self.assertEqual(state["desk"]["version"], 1)
        storage.export(self.root, self.root / "ops-backup")
        with sqlite3.connect(self.root / "ops-backup/cases.db") as db:
            import operations

            self.assertEqual(operations.load(db)["version"], 1)

    def test_refresh(self):
        with storage.pg(self.root, "demo") as conn:
            conn.execute("update runtime set next_check=now()")
            jobs.schedule(conn)
            conn.execute("update runtime set next_check=now()")
            jobs.schedule(conn)
            self.assertEqual(jobs.metrics(conn)["pending"], 1)
        with patch("app.investigate", return_value=("Review", "Verify", ["Checked"])):
            jobs.once("demo")
        self.assertEqual(app.payload("demo", {})["health"]["pending"], 0)


if __name__ == "__main__":
    unittest.main()
