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

    async def test_collaboration_approval(self):
        s = await self.finish(self.fresh(team=True))
        m = s["memory"]
        self.assertEqual(m["evidence"]["archive"]["INV-1047"], "dispute")
        self.assertEqual(m["review"]["INV-1047"]["remaining"], 175000)
        self.assertEqual(sorted(m["draft"]), ["INV-1046", "INV-1048"])
        with self.assertRaises(HTTPException):
            await w.advance(s, "approve", ["INV-1046"])
        broken = copy.deepcopy(s)
        broken["memory"]["evidence"]["archive"].clear()
        with self.assertRaises(HTTPException):
            await w.advance(broken, "approve", sorted(m["draft"]))
        await w.advance(s, "approve", sorted(m["draft"]))
        self.assertEqual(m["execution"]["external_writes"], 0)

    async def test_model_cannot_skip_checks(self):
        import agency as a

        choices = [
            a.Strategy(lead="email", output="report"),
            a.Email(request="finish"),
            a.Payment(request="finish"),
            a.Critic(verdict="pass"),
            a.Critic(verdict="pass"),
        ]
        with patch("agency.infer", side_effect=[(v, 1) for v in choices]) as model:
            s = await self.finish(
                w.initial(
                    w.Goal(goal="Give me a snapshot of arrears", team=True, local=True),
                    True,
                )
            )
        self.assertEqual(model.call_count, 5)
        self.assertEqual(s["trace"][1]["role"], "email")
        self.assertEqual(s["memory"]["analytics"]["held"], 4)
        self.assertNotIn("draft", s["memory"])
        self.assertNotIn("Westbank", str(model.call_args_list))
        self.assertEqual(sum(t["source"] == "tool" for t in s["trace"]), 2)
        with self.assertRaises(ValueError):
            a.Payment.model_validate_json('{"request":"approve"}')
        with self.assertRaises(ValueError):
            a.Critic.model_validate_json('{"verdict":"pass","amount":42}')

    async def test_model_failure_blocks_drafts(self):
        with patch("agency.infer", side_effect=TimeoutError) as model:
            s = await self.finish(
                w.initial(w.Goal(goal=GOAL, team=True, local=True), True)
            )
        self.assertTrue(s["degraded"])
        self.assertEqual(model.call_count, 1)
        self.assertFalse(s["memory"]["draft"])

    async def test_review_memory_and_race(self):
        async def run():
            s = self.fresh(team=True)
            key = self.store.create(s)
            while s["status"] == "ready":
                self.store.commit(key, await w.advance(s, "advance"))
            return key, s

        stale, old = await run()
        key, s = await run()
        with self.assertRaises(HTTPException):
            await w.advance(s, "return", remember="INV-1047")
        self.store.commit(key, await w.advance(s, "return", remember="INV-1046"))
        self.store = w.Store(self.store.path)
        with self.assertRaises(HTTPException):
            self.store.commit(
                stale, await w.advance(old, "approve", sorted(old["memory"]["draft"]))
            )
        self.assertEqual(self.store.read(stale)["status"], "approval")
        _, fresh = await run()
        self.assertEqual(list(fresh["memory"]["draft"]), ["INV-1048"])
        import time

        with patch("workspace.time.time", return_value=time.time() + 8 * 86400):
            _, later = await run()
            self.assertIn("INV-1046", later["memory"]["draft"])

    async def test_event_idempotency(self):
        app = FastAPI()
        app.include_router(w.api(self.store.path, False, self.slots))
        # Deliberately defer lifespan so a restarted worker picks up the event.
        c = TestClient(app)
        self.addCleanup(c.close)
        for i, (kind, ref) in enumerate(
            [("payment", "INV-1047"), ("email", "INV-1043"), ("invoice", "INV-1046")]
        ):
            data = dict(kind=kind, ref=ref, event_id=str(i) * 16)
            key = c.post("/work/events", json=data).json()["token"]
            self.assertEqual(c.post("/work/events", json=data).status_code, 409)
            await w.drain(self.store, False, self.slots)
            s = self.store.read(key)
            self.assertEqual(list(s["memory"]["invoice"]), [ref])
            self.assertEqual(
                s["status"], "approval" if kind == "invoice" else "complete"
            )
            self.assertNotIn("execution", s["memory"])

    async def test_critic_receives_conflict_feedback(self):
        import agency as a

        def respond(schema, facts):
            if schema is a.Strategy:
                return schema(lead="payment", output="report"), 1
            if schema is a.Critic:
                return schema(verdict="hold" if "correction" in facts else "pass"), 1
            return schema(request="archive" if schema is a.Payment else "remittance"), 1

        with patch("agency.infer", side_effect=respond) as model:
            s = await self.finish(
                w.initial(w.Goal(goal=GOAL, team=True, local=True), True)
            )
        self.assertEqual(model.call_count, 5)
        self.assertEqual(
            [x["action"] for x in s["trace"] if x["role"] == "critic"], ["pass", "hold"]
        )
        self.assertNotIn("INV-1047", s["memory"]["draft"])
