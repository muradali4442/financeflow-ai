"""One fictional business day. Only the supervisor can assemble agent inputs."""

from __future__ import annotations

import asyncio
import json
import logging
import operator
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, TypedDict

from fastapi import APIRouter, HTTPException
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import Field

import investigation as lab
import operations
import routing
from contracts import StrictInput

# reference, client, days overdue, cents, statement entries, mailbox
FIXTURES = [
    (
        "INV-1042",
        "Northmill Studio",
        4,
        450000,
        [300000, 150000],
        "We paid in two transfers.",
    ),
    (
        "INV-1043",
        "Birch & Co",
        6,
        1280000,
        [1245000],
        "We deducted EUR 350 for damaged goods.",
    ),
    ("INV-1044", "Cobalt Works", 11, 87500, [87500, 87500], "We may have paid twice."),
    (
        "INV-1045",
        "Hafen Technik",
        18,
        216000,
        [],
        "Die Rechnung wurde bereits bezahlt.",
    ),
    ("INV-1046", "Elm Press", 3, 92000, [], ""),
    ("INV-1047", "Westbank Paper", 23, 300000, [125000], ""),
    ("INV-1048", "Fjord Ceramics", 28, 187550, [], ""),
    ("INV-1049", "Pine Supply", 38, 73500, [73500], ""),
    ("INV-1050", "Delta Office", 52, 245000, [], ""),
    ("INV-1051", "Moor Textiles", 43, 340000, [], "Has the transfer reached you yet?"),
]
DAY = date(2026, 1, 31)
POLICIES = {
    "P1": "Draft only for an unpaid, undisputed balance with no conflicting message.",
    "P2": "Pause collections for disputes, possible duplicates or unverified payment claims.",
    "P3": "When the statement is unavailable, show unknown balances and suppress all drafts.",
}


class Goal(StrictInput):
    goal: str = Field(min_length=3, max_length=360)
    outage: bool = False
    local: bool = False


class Step(StrictInput):
    token: str = Field(min_length=24, max_length=64)
    revision: int = Field(ge=0)
    action: Literal["advance", "approve", "return"] = "advance"


def plan(goal):
    text = " ".join(goal.lower().split())
    if re.search(
        r"\b(send|submit|post|delete|pay|refund|approve|transfer money|ignore|execute|versenden|löschen|senden|überweisen)\b",
        text,
    ):
        raise ValueError(
            "This workspace investigates and drafts only. Remove execution instructions."
        )
    periods = re.findall(r"(?<!\d)(\d{1,4})[ -]*(?:days?|tage[n]?)\b", text)
    if len(periods) > 1 or re.search(
        r"\b(older|over |before|since|months?|weeks?|more than|between|älter|wochen|monate)\b|[<>]|\d{5}|-\d",
        text,
    ):
        raise ValueError("Use one window, for example 'last 30 days'.")
    days = int(periods[0]) if periods else 30
    if not 1 <= days <= 90:
        raise ValueError("Choose 1 to 90 days.")
    if any(n not in periods for n in re.findall(r"\d+", text)):
        raise ValueError("Only a day window is supported. Remove other numbers.")
    tasks = []
    for name, pattern in (
        (
            "investigate",
            "overdue|investigat|invoice|reconcil|payment|dispute|unpaid|receivable|überfällig|rechnung|zahlung|prüf",
        ),
        ("draft", "remind|draft|mahnung|erinnerung"),
        ("report", "report|summar|analys|analyz|bericht|übersicht"),
    ):
        if re.search(pattern, text):
            tasks.append(name)
    if not tasks or re.search(
        r"\b(except|excluding|without|no|not|never|don't|do not|keine?|nicht|ohne)\b",
        text,
    ):
        raise ValueError(
            "Try 'Check overdue invoices, draft reminders and report for the last 30 days'."
        )
    return dict(days=days, tasks=tasks)


def ledger(days):
    return {
        ref: dict(
            client=client, age=age, cents=cents, due=str(DAY - timedelta(days=age))
        )
        for ref, client, age, cents, _, _ in FIXTURES
        if age <= days
    }


def mailbox(refs, local):
    replies = {}
    for ref, _, _, _, _, message in FIXTURES:
        if ref not in refs or not message:
            continue
        text = ref + ". " + message
        intent = lab.rules(text)
        route = routing.choose(text, intent, local, False)
        if route.path == "model":
            try:
                intent = lab.classify(text)
            except (OSError, ValueError, TypeError, KeyError):
                intent = "unverified"
        replies[ref] = dict(text=message, intent=intent, route=route.path)
    return replies


def statement(rows, outage):
    if outage:
        return {ref: None for ref in rows}
    lines = ["transaction,date,company,customer,invoice,currency,amount"]
    for ref, client, _, _, entries, _ in FIXTURES:
        if ref not in rows:
            continue
        for amount in entries:
            lines.append(
                f"TX{840 + len(lines)},2026-01-30,demo,{client},{ref},EUR,{Decimal(amount) / 100:.2f}"
            )
    # Deliberate same-amount decoy for a different payer.
    lines.append("TX9999,2026-01-30,demo,Other payer,INV-1046,EUR,920.00")
    bank = operations.parse_statement("\n".join(lines), "demo", DAY, [])
    index = {
        k: dict(
            company="demo",
            ref=k,
            status="Review",
            currency="EUR",
            client=r["client"],
            amount=Decimal(r["cents"]) / 100,
        )
        for k, r in rows.items()
    }
    linked = {ref: [] for ref in rows}
    for item in operations.candidates(index, bank):
        if item["key"]:
            linked[item["key"]].append(
                dict(id=item["transaction"], cents=int(Decimal(item["amount"]) * 100))
            )
    return linked


def risks(data):
    findings = {}
    for ref, row in data["invoice"].items():
        entries = data["payment"][ref]
        msg = data["email"].get(ref)
        paid = None if entries is None else sum(e["cents"] for e in entries)
        remaining = None if paid is None else max(row["cents"] - paid, 0)
        if paid is None:
            status, reason, code = "Hold", "Bank evidence unavailable", "P3"
        elif paid > row["cents"] or (msg and msg["intent"] == "duplicate"):
            status, reason, code = "Hold", "Possible duplicate transfer", "P2"
        elif msg and msg["intent"] == "dispute":
            status, reason, code = "Hold", "Disputed charge", "P2"
        elif remaining == 0:
            status, reason, code = "Matched", "Linked transfers cover the invoice", "P1"
        elif msg:
            status, reason, code = (
                "Hold",
                "Customer claim conflicts with bank evidence",
                "P2",
            )
        elif paid:
            status, reason, code = (
                "Open",
                "Partially paid · request the balance only",
                "P1",
            )
        else:
            status, reason, code = "Open", "No linked payment or customer claim", "P1"
        findings[ref] = dict(
            status=status, reason=reason, policy=code, remaining=remaining
        )
    return findings


def review(data):
    result = {}
    for ref, e in data["risk"].items():
        linked = data["payment"][ref]
        amount = data["invoice"][ref]["cents"]
        msg = data["email"].get(ref)
        total = None if linked is None else sum(x["cents"] for x in linked)
        if e["policy"] not in data["knowledge"]:
            raise ValueError("Unverified policy")
        if (
            total is None
            or total > amount
            or (
                msg
                and (
                    total != amount
                    or msg["intent"] != "payment"
                    or msg["route"] == "human"
                )
            )
        ):
            result[ref] = {**e, "status": "Hold"}
        elif total == amount:
            result[ref] = {
                **e,
                "status": "Matched" if e["status"] != "Hold" else "Hold",
            }
        elif e["remaining"] != amount - total:
            raise ValueError("Conflicting balance")
        else:
            result[ref] = e
    return result


def analytics(rows):
    return dict(
        count=len(rows),
        open=sum(r["status"] == "Open" for r in rows.values()),
        held=sum(r["status"] == "Hold" for r in rows.values()),
        matched=sum(r["status"] == "Matched" for r in rows.values()),
        outstanding=None
        if any(r["remaining"] is None for r in rows.values())
        else sum(r["remaining"] for r in rows.values()),
    )


def draft(data):
    return {
        ref: operations.reminder(
            dict(
                **data["invoice"][ref],
                ref=ref,
                amount=Decimal(r["remaining"]) / 100,
                currency="EUR",
            ),
            "EN",
        )
        for ref, r in data["review"].items()
        if r["status"] == "Open"
    }


def verify(data):
    if "analytics" in data and data["analytics"] != analytics(data["review"]):
        raise ValueError("Report mismatch")
    if "draft" in data:
        if data["draft"] != draft(data):
            raise ValueError("Draft mismatch")
        for ref in data["draft"]:
            entries = data["payment"][ref]
            if (
                entries is None
                or ref in data["email"]
                or sum(x["cents"] for x in entries) >= data["invoice"][ref]["cents"]
            ):
                raise ValueError("Unsafe reminder")
    return {
        "checked": len(data["review"]),
        "drafts": len(data.get("draft", {})),
        "writes": 0,
    }


# An edge grants read access to that role's output. No agent gets the database or a write adapter.
DEPS = {
    "invoice": [],
    "email": ["invoice"],
    "payment": ["invoice"],
    "knowledge": [],
    "risk": ["invoice", "email", "payment"],
    "review": ["invoice", "email", "payment", "knowledge", "risk"],
    "analytics": ["review"],
    "draft": ["invoice", "review"],
    "qa": ["review", "invoice", "payment", "email", "draft", "analytics"],
}


def schedule(tasks):
    selected = set(DEPS)
    if "draft" not in tasks:
        selected.remove("draft")
    if "report" not in tasks:
        selected.remove("analytics")
    deps = {
        k: [i for i in v if i in selected] for k, v in DEPS.items() if k in selected
    }
    waves = []
    pending = set(selected)
    while pending:
        ready = [k for k in deps if k in pending and not pending.intersection(deps[k])]
        if not ready:
            raise ValueError("Invalid dependency cycle")
        waves.append(ready)
        pending.difference_update(ready)
    return waves


def agent(role, d, config):
    if role == "invoice":
        return ledger(config["days"])
    if role == "knowledge":
        return POLICIES.copy()
    if role == "email":
        return mailbox(list(d["invoice"]), config["local"])
    if role == "payment":
        return statement(d["invoice"], config["outage"])
    if role == "analytics":
        return analytics(d["review"])
    return {"risk": risks, "review": review, "draft": draft, "qa": verify}[role](d)


class Wave(TypedDict, total=False):
    inputs: dict
    output: Annotated[list, operator.add]


def delegate(s):
    state = s["inputs"]
    jobs = []
    for role in state["waves"][state["revision"]]:
        data = {k: state["memory"][k] for k in DEPS[role] if k in state["memory"]}
        if role == "email":
            data["invoice"] = list(data["invoice"])
        config = {
            k: state[k]
            for k in {
                "invoice": ["days"],
                "email": ["local"],
                "payment": ["outage"],
            }.get(role, [])
        }
        jobs.append(Send(role, dict(data=json.loads(json.dumps(data)), config=config)))
    return jobs


def worker(role):
    async def invoke(job):
        start = time.perf_counter()
        result = await asyncio.to_thread(agent, role, job["data"], job["config"])
        event = dict(
            role=role,
            reads=list(job["data"]),
            ms=round(1000 * (time.perf_counter() - start), 2),
            records=len(result)
            if role not in ("analytics", "qa")
            else result.get("count", result.get("checked")),
        )
        return {"output": [(role, result, event)]}

    return invoke


_graph = StateGraph(Wave)
for _role in DEPS:
    _graph.add_node(_role, worker(_role))
    _graph.add_edge(_role, END)
_graph.add_conditional_edges(START, delegate, list(DEPS))
GRAPH = _graph.compile()


def initial(spec, local):
    if spec.local and not local:
        raise ValueError("Local model disabled")
    config = plan(spec.goal)
    return dict(
        **config,
        waves=schedule(config["tasks"]),
        outage=spec.outage,
        local=spec.local,
        memory={},
        events=[],
        revision=0,
        status="ready",
    )


async def advance(state, action):
    if state["status"] == "ready" and action == "advance":
        result = await GRAPH.ainvoke({"inputs": state})
        for role, output, event in result["output"]:
            state["memory"][role] = output
            state["events"].append(event)
        state["revision"] += 1
        if state["revision"] == len(state["waves"]):
            state["status"] = "approval" if state["memory"].get("draft") else "complete"
    elif state["status"] == "approval" and action in ("approve", "return"):
        verify(state["memory"])
        state["status"] = "simulated" if action == "approve" else "returned"
        state["memory"]["execution"] = dict(
            action=action, refs=list(state["memory"]["draft"]), external_writes=0
        )
        state["events"].append(
            dict(
                role="execution",
                reads=["draft", "qa"],
                records=len(state["memory"]["draft"]),
                ms=0,
            )
        )
        state["revision"] += 1
    else:
        raise HTTPException(409, "This step is no longer available.")
    return state


class Store:
    def __init__(self, path):
        self.path = path

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=4)
        db.execute(
            "CREATE TABLE IF NOT EXISTS runs(token TEXT PRIMARY KEY, rev INTEGER, body TEXT, expiry REAL)"
        )
        return db

    def create(self, state):
        token = secrets.token_urlsafe(32)
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM runs WHERE expiry<=?", (time.time(),))
            if db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] >= 256:
                raise HTTPException(429, "Lab run limit reached")
            db.execute(
                "INSERT INTO runs VALUES(?,?,?,?)",
                (token, 0, json.dumps(state), time.time() + 86400),
            )
        return token

    def read(self, token):
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT body FROM runs WHERE token=? AND expiry>?", (token, time.time())
            ).fetchone()
        if not row:
            raise HTTPException(404, "Unknown or expired run")
        return json.loads(row[0])

    def commit(self, token, state):
        with closing(self.connect()) as db, db:
            if (
                db.execute(
                    "UPDATE runs SET body=?,rev=? WHERE token=? AND rev=? AND expiry>?",
                    (
                        json.dumps(state),
                        state["revision"],
                        token,
                        state["revision"] - 1,
                        time.time(),
                    ),
                ).rowcount
                != 1
            ):
                raise HTTPException(409, "Checkpoint changed. Resume to refresh.")

    def pending(self):
        with closing(self.connect()) as db:
            return [
                r[0]
                for r in db.execute(
                    "SELECT token FROM runs WHERE expiry>? AND json_extract(body,'$.queued')=1 AND json_extract(body,'$.status')='ready' ORDER BY rowid",
                    (time.time(),),
                )
            ]


async def drain(store, local, slots):
    # The demo runs one ASGI worker. Each commit is guarded by a revision.
    for token in await asyncio.to_thread(store.pending):
        if not slots.acquire(False):
            return
        try:
            state = await asyncio.to_thread(store.read, token)
            while state["status"] == "ready" and state.get("queued"):
                prior = state["revision"]
                if state["local"] and not local:
                    state["local"] = False
                try:
                    state = await advance(state, "advance")
                except Exception as exc:
                    logging.getLogger("uvicorn.error").error(
                        "Workspace paused: %s", type(exc).__name__
                    )
                    state = await asyncio.to_thread(store.read, token)
                    if state["revision"] != prior:
                        break
                    state["queued"] = False
                    # Keep the last complete wave for a manual retry.
                    with closing(store.connect()) as db, db:
                        db.execute(
                            "UPDATE runs SET body=? WHERE token=? AND rev=?",
                            (json.dumps(state), token, prior),
                        )
                    break
                state["queued"] = state["status"] == "ready"
                await asyncio.to_thread(store.commit, token, state)
        except HTTPException:
            continue
        finally:
            slots.release()


def api(path: Path, local, slots):
    store = Store(path)
    wake = asyncio.Event()

    async def pump():
        while True:
            wake.clear()
            try:
                await drain(store, local, slots)
            except sqlite3.Error:
                logging.getLogger("uvicorn.error").error(
                    "Workspace checkpoint storage unavailable"
                )
            try:
                await asyncio.wait_for(wake.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(pump())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    router = APIRouter(prefix="/work", lifespan=lifespan)

    @router.post("/queue")
    async def enqueue(spec: Goal):
        try:
            state = initial(spec, local)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        state["queued"] = True
        token = await asyncio.to_thread(store.create, state)
        wake.set()
        return dict(token=token, state=state)

    @router.post("/plan")
    def start(spec: Goal):
        try:
            state = initial(spec, local)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return dict(token=store.create(state), state=state)

    @router.post("/step")
    async def step(data: Step):
        state = await asyncio.to_thread(store.read, data.token)
        if state.get("queued"):
            raise HTTPException(409, "Background work in progress. Resume to refresh.")
        if state["local"] and not local:
            state["local"] = False
        if data.revision != state["revision"]:
            raise HTTPException(409, "Checkpoint changed. Resume to refresh.")
        if not slots.acquire(False):
            raise HTTPException(429, "Both workers are busy.")
        try:
            state = await advance(state, data.action)
            await asyncio.to_thread(store.commit, data.token, state)
            return state
        finally:
            slots.release()

    @router.post("/resume")
    def resume(data: Step):
        return store.read(data.token)

    @router.get("/config")
    def config():
        return dict(local=local, day=str(DAY))

    return router
