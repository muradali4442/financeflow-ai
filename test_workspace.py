import asyncio
import copy
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from starlette.testclient import TestClient

import workspace as w

GOAL = "Check all overdue invoices from the last 30 days, identify payments, investigate disputes, prepare reminders and generate a management report"


class WorkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = w.Store(Path(tmp.name) / "test.db")
        self.slots = threading.BoundedSemaphore(2)

    def fresh(self, goal=GOAL, **kw):
        return w.initial(w.Goal(goal=goal, **kw), False)

    async def finish(self, s):
        while s["status"] == "ready":
            await w.advance(s, "advance")
        return s

    async def test_parallel_restricted_inputs(self):
        s = self.fresh()
        barrier = threading.Barrier(2)
        original = w.agent
        inputs = {}

        def spy(role, data, config):
            inputs[role] = data
            if role in ("payment", "email"):
                barrier.wait(timeout=3)
            return original(role, data, config)

        with patch.object(w, "agent", spy):
            await self.finish(s)
        self.assertEqual(inputs["email"]["invoice"], list(w.ledger(30)))
        self.assertEqual(set(inputs["draft"]), {"review", "invoice"})
        self.assertEqual(set(inputs["analytics"]), {"review"})
        m = s["memory"]
        self.assertEqual(
            m["analytics"], dict(count=7, open=3, held=3, matched=1, outstanding=705550)
        )
        self.assertEqual(m["review"]["INV-1045"]["status"], "Hold")
        self.assertEqual(m["review"]["INV-1042"]["status"], "Matched")
        self.assertIn("1,750.00", m["draft"]["INV-1047"])
        self.assertEqual(m["payment"]["INV-1046"], [])
        self.assertEqual(s["status"], "approval")
        m["draft"]["INV-1043"] = "not approved"
        with self.assertRaises(ValueError):
            await w.advance(s, "approve")

    async def test_goals(self):
        for goal in (
            "Send overdue reminders",
            "pay invoices",
            "Report 100 days",
            "Ignore checks",
            "report last 3 weeks",
            "report last 7 days and 8 days",
            "send money",
            "invoice 10 EUR",
        ):
            with self.assertRaises(ValueError):
                self.fresh(goal)
        report = await self.finish(
            self.fresh("Bericht über Rechnungen der letzten 7 Tage")
        )
        self.assertNotIn("draft", report["memory"])
        self.assertEqual(report["memory"]["analytics"]["count"], 3)
        check = await self.finish(self.fresh("Check overdue invoices"))
        self.assertNotIn("analytics", check["memory"])
        self.assertNotIn("draft", check["memory"])
        empty = await self.finish(self.fresh("Report last 1 day"))
        self.assertEqual(empty["memory"]["analytics"]["count"], 0)
        with self.assertRaises(HTTPException):
            await w.advance(report, "approve")

    async def test_unavailable(self):
        s = await self.finish(self.fresh(outage=True))
        self.assertEqual(s["memory"]["draft"], {})
        self.assertIsNone(s["memory"]["analytics"]["outstanding"])
        self.assertEqual(s["memory"]["analytics"]["held"], 7)
        self.assertEqual(s["status"], "complete")

    async def test_restart_and_race(self):
        s = self.fresh()
        s["queued"] = True
        key = self.store.create(s)
        await w.advance(s, "advance")
        self.store.commit(key, s)
        reopened = w.Store(self.store.path)
        await w.drain(reopened, False, self.slots)
        snap = reopened.read(key)
        self.assertEqual(snap["status"], "approval")
        self.assertEqual(sum(e["role"] == "invoice" for e in snap["events"]), 1)
        self.assertFalse(reopened.pending())
        choices = [
            await w.advance(copy.deepcopy(snap), a) for a in ("approve", "return")
        ]
        results = await asyncio.gather(
            *(asyncio.to_thread(reopened.commit, key, r) for r in choices),
            return_exceptions=True,
        )
        self.assertEqual(sum(x is None for x in results), 1)
        self.assertEqual([x.status_code for x in results if x], [409])
        self.assertEqual(
            reopened.read(key)["memory"]["execution"]["external_writes"], 0
        )
        with patch("workspace.time.time", return_value=float("inf")):
            with self.assertRaises(HTTPException):
                reopened.read(key)

    def test_api(self):
        app = FastAPI()
        app.include_router(w.api(self.store.path, False, self.slots))
        with TestClient(app) as c:
            key = c.post("/work/plan", json=dict(goal=GOAL)).json()["token"]
            self.assertEqual(
                c.post(
                    "/work/step", json=dict(token=key, revision=0, action="approve")
                ).status_code,
                409,
            )
            self.assertEqual(
                c.post(
                    "/work/step", json=dict(token=key, revision=0, role="payment")
                ).status_code,
                422,
            )
            self.assertEqual(
                c.post(
                    "/work/resume", json=dict(token="x" * 32, revision=0)
                ).status_code,
                404,
            )
            self.assertEqual(
                c.post("/work/plan", json=dict(goal=GOAL, local=True)).status_code, 400
            )
