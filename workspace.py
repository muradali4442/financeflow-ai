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

import agency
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
    team: bool = False


class Trigger(StrictInput):
    event_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{16,64}$")
    kind: Literal["invoice", "payment", "email"]
    ref: str = Field(pattern=r"^INV-10[0-9]{2}$")
    local: bool = False


class Step(StrictInput):
    token: str = Field(min_length=24, max_length=64)
    revision: int = Field(ge=0)
    action: Literal["advance", "approve", "return"] = "advance"

    confirmed: list[str] = Field(default_factory=list, max_length=10)
    remember: str | None = None


def plan(goal, flexible=False):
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
    if (not tasks and not flexible) or re.search(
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
        rows = ledger(config["days"])
        return {
            k: v
            for k, v in rows.items()
            if not config.get("scope") or k == config["scope"]
        }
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
            k: state.get(k)
            for k in {
                "invoice": ["days", "scope"],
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
    config = plan(spec.goal, spec.team and spec.local)
    extra = {}
    if spec.team:
        extra.update(team=True, trace=[], model_enabled=spec.local)
        strategy = agency.choose(
            extra,
            "supervisor",
            {"goal": spec.goal},
            agency.Strategy(
                lead="payment",
                output="report" if "report" in config["tasks"] else "investigation",
            ),
        )
        if strategy.output == "unsupported" or (
            not config["tasks"] and extra.get("degraded")
        ):
            raise ValueError("Could not establish a receivables goal.")
        extra["lead"] = strategy.lead
        if not config["tasks"]:
            config["tasks"] = ["investigate"]
        if strategy.output == "report" and "report" not in config["tasks"]:
            config["tasks"].append("report")
    return dict(
        **config,
        **extra,
        waves=schedule(config["tasks"]),
        outage=spec.outage,
        local=spec.local,
        memory={},
        events=[],
        revision=0,
        status="ready",
    )


async def advance(state, action, confirmed=None, remember=None):
    if remember is not None and (
        action != "return" or remember not in state["memory"].get("draft", {})
    ):
        raise HTTPException(409, "Choose a proposed draft to return.")
    if state["status"] == "ready" and action == "advance":
        result = await GRAPH.ainvoke({"inputs": state})
        for role, output, event in result["output"]:
            state["memory"][role] = output
            state["events"].append(event)
        if "risk" in state["waves"][state["revision"]]:
            if state.get("team"):
                await asyncio.to_thread(agency.investigate, state)
            for ref, item in state["memory"]["risk"].items():
                if item["status"] == "Open" and ref in state.get("holds", []):
                    item.update(
                        status="Hold",
                        reason="Reviewer requested verification",
                        policy="P2",
                    )
        state["revision"] += 1
        if state["revision"] == len(state["waves"]):
            state["status"] = "approval" if state["memory"].get("draft") else "complete"
    elif state["status"] == "approval" and action in ("approve", "return"):
        m = state["memory"]
        if verify(m) != m["qa"]:
            raise HTTPException(409, "QA record changed.")
        if action == "approve" and state.get("team"):
            if confirmed != sorted(m["draft"]):
                raise HTTPException(409, "Confirm the exact draft list.")
            for ref in confirmed:
                sources = ["archive"] + (["remittance"] if m["payment"][ref] else [])
                if state.get("degraded") or any(
                    m.get("evidence", {}).get(k, {}).get(ref) != "clear"
                    for k in sources
                ):
                    raise HTTPException(409, "Unverified evidence.")
        if remember:
            state["remember"] = remember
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
        db.execute(
            "CREATE TABLE IF NOT EXISTS holds(ref TEXT PRIMARY KEY, expiry REAL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS triggers(id TEXT PRIMARY KEY, token TEXT)"
        )
        return db

    def create(self, state):
        token = secrets.token_urlsafe(32)
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM runs WHERE expiry<=?", (time.time(),))
            db.execute(
                "DELETE FROM triggers WHERE token NOT IN (SELECT token FROM runs)"
            )
            if state.get("trigger"):
                if not db.execute(
                    "INSERT OR IGNORE INTO triggers VALUES(?,?)",
                    (state["trigger"]["event_id"], token),
                ).rowcount:
                    raise HTTPException(409, "Event already accepted.")
            db.execute("DELETE FROM holds WHERE expiry<=?", (time.time(),))
            scope = ledger(state["days"])
            state["holds"] = [
                r
                for (r,) in db.execute("SELECT ref FROM holds")
                if r in scope and state.get("scope", r) == r
            ]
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

            if state["status"] == "returned" and state.get("remember"):
                db.execute(
                    "INSERT OR REPLACE INTO holds VALUES(?,?)",
                    (state["remember"], time.time() + 7 * 86400),
                )
            if state["status"] == "simulated":
                for (ref,) in db.execute(
                    "SELECT ref FROM holds WHERE expiry>?", (time.time(),)
                ):
                    if ref in state["memory"]["draft"]:
                        raise HTTPException(
                            409, "New reviewer hold. Start a fresh investigation."
                        )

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
                    state.update(model_enabled=False, degraded=True)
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

    async def create(spec, queued, trigger=None):
        if not slots.acquire(False):
            raise HTTPException(429, "Both workers are busy.")
        try:
            state = await asyncio.to_thread(initial, spec, local)
            if trigger:
                state.update(trigger=trigger.model_dump(), scope=trigger.ref)
            state["queued"] = queued
            token = await asyncio.to_thread(store.create, state)
            if queued:
                wake.set()
            return dict(token=token, state=state)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        finally:
            slots.release()

    @router.post("/events")
    async def receive(event: Trigger):
        if not any(
            r == event.ref
            and (
                event.kind == "invoice"
                or (event.kind == "payment" and entries)
                or (event.kind == "email" and msg)
            )
            for r, _, _, _, entries, msg in FIXTURES
        ):
            raise HTTPException(400, "Unknown fixture event")
        return await create(
            Goal(
                goal=f"Investigate {event.kind} for the last 90 days and draft reminders and report",
                team=True,
                local=event.local,
            ),
            True,
            event,
        )

    @router.post("/queue")
    async def enqueue(spec: Goal):
        return await create(spec, True)

    @router.post("/plan")
    async def start(spec: Goal):
        return await create(spec, False)

    @router.post("/step")
    async def step(data: Step):
        state = await asyncio.to_thread(store.read, data.token)
        if state.get("queued"):
            raise HTTPException(409, "Background work in progress. Resume to refresh.")
        if state["local"] and not local:
            state["local"] = False
            state.update(model_enabled=False, degraded=True)
        if data.revision != state["revision"]:
            raise HTTPException(409, "Checkpoint changed. Resume to refresh.")
        if not slots.acquire(False):
            raise HTTPException(429, "Both workers are busy.")
        try:
            state = await advance(state, data.action, data.confirmed, data.remember)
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
