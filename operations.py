"""Private per-workspace operations, co-ordinated by a read-only LangGraph."""

import csv
import io
import json
from access import COMPANY
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from statistics import median
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export import SpanExporter
from threading import Lock

import storage

COMMANDS = {
    "statement",
    "decision",
    "memory",
    "preference",
    "payment_history",
    "brief",
    "policy",
    "automation",
}


# Per-process timings only. Never export invoice fields or customer messages.
class Times(SpanExporter):
    def __init__(self):
        super().__init__()
        self.guard = Lock()
        self.timings = {}

    def export(self, spans):
        from opentelemetry.sdk.trace.export import SpanExportResult

        with self.guard:
            for span in spans:
                self.timings[span.name] = round(
                    (span.end_time - span.start_time) / 1e6, 2
                )
        return SpanExportResult.SUCCESS

    def snapshot(self):
        with self.guard:
            return dict(self.timings)


provider = TracerProvider()
timings = Times()
provider.add_span_processor(SimpleSpanProcessor(timings))
tracer = provider.get_tracer("financeflow.operations")


def setup(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS operations (id text primary key, body text not null)"
    )


def load(db):
    row = db.execute("select body from operations where id='desk'").fetchone()
    return (
        json.loads(row[0])
        if row
        else dict(
            version=0, bank=[], memory={}, days=[], events=[], policies=[], mail=False
        )
    )


def store(db, desk):
    db.execute(
        "insert into operations(id,body) values('desk',?) on conflict(id) do update set body=excluded.body",
        (json.dumps(desk),),
    )


def customer(r):
    # Unknown partner identifiers never join unrelated records by display name.
    return (
        str(r.get("company", "demo"))
        + "/"
        + str(r.get("partner") or "invoice-" + r["key"])
    )


def scope(r):
    return str(r.get("company", "demo"))


def money(n):
    return Decimal(str(n))


def parse_statement(text, company, today, existing):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
    if reader.fieldnames != [
        "transaction",
        "date",
        "company",
        "customer",
        "invoice",
        "currency",
        "amount",
    ]:
        raise ValueError("Unexpected columns")
    seen = {(x["company"], x["transaction"]): x for x in existing}
    added = []
    for row in reader:
        if (
            len(added) >= 200
            or None in row
            or not all(v and v == v.strip() and len(v) <= 160 for v in row.values())
        ):
            raise ValueError("Invalid statement")
        if (
            not re.fullmatch(r"[A-Za-z0-9._/-]{1,80}", row["transaction"])
            or row["company"] != company
            or date.fromisoformat(row["date"]) > today
            or not re.fullmatch("[A-Z]{3}", row["currency"])
            or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?", row["amount"])
            or money(row["amount"]) <= 0
        ):
            raise ValueError("Invalid amount, date or company")
        row["amount"] = format(money(row["amount"]), ".2f")
        key = (company, row["transaction"])
        if key in seen:
            if any(seen[key][k] != v for k, v in row.items()):
                raise ValueError("Conflicting transaction")
            continue
        seen[key] = row
        added.append(row)
    if not added:
        raise ValueError("Empty or previously imported statement")
    return added


def candidates(rows, bank):
    matches = []
    groups = defaultdict(list)
    index = defaultdict(list)
    for k, r in rows.items():
        if r["status"] != "Closed":
            index[(scope(r), r["ref"], r["currency"], r["client"].casefold())].append(k)
    for i, tx in enumerate(bank):
        potential = index[
            (tx["company"], tx["invoice"], tx["currency"], tx["customer"].casefold())
        ]
        key = potential[0] if len(potential) == 1 else None
        item = dict(
            index=i,
            key=key,
            possible=potential,
            kind="Ambiguous" if potential else "Unmatched",
            **tx,
        )
        if key and tx.get("decision") != "dismiss":
            groups[key].append(item)
        if tx.get("decision") == "dismiss":
            item["kind"] = "Dismissed"
        matches.append(item)
    for key, items in groups.items():
        total = sum(money(x["amount"]) for x in items)
        left = money(rows[key]["amount"]) - total
        for item in items:
            item.update(
                remaining=str(left),
                kind="Excess"
                if left < 0
                else "Partial"
                if left
                else "Exact"
                if len(items) == 1
                else "Split",
            )
            if (
                rows[key].get("credits")
                or rows[key].get("document")
                or rows[key]["status"] == "Dispute"
            ):
                item["kind"] = "Check evidence"
            if item.get("decision") == "accept" and item.get("basis") != [
                key,
                rows[key]["version"],
                str(total),
            ]:
                item["kind"] = "Recheck"
    return matches


class Team(TypedDict, total=False):
    rows: dict
    desk: dict
    today: date
    matches: list
    queue: list
    customers: dict
    forecast: list


def reconcile(s):
    with tracer.start_as_current_span("bank.compare"):
        return {"matches": candidates(s["rows"], s["desk"]["bank"])}


def prioritize(s):
    with tracer.start_as_current_span("collections.triage"):
        queue = []
        linked = defaultdict(list)
        for entry in s["matches"]:
            if entry["kind"] != "Dismissed":
                for invoice in entry["possible"]:
                    linked[invoice].append(entry)
        clients = {}
        for key, r in s["rows"].items():
            ref = customer(r)
            client = clients.setdefault(
                ref,
                dict(
                    name=r["client"],
                    company=scope(r),
                    keys=[],
                    **s["desk"]["memory"].get(ref, {}),
                ),
            )
            client["keys"].append(key)
            if r["status"] == "Closed":
                continue
            days = max(0, (s["today"] - date.fromisoformat(r["due"])).days)
            history = client.get("history", [])
            late = sum(h["days"] > 0 for h in history)
            missed = bool(r.get("missed") and r["missed"] < str(s["today"]))
            score = min(
                100,
                min(days, 45)
                + 30 * missed
                + 15 * (r["status"] == "Dispute")
                + (round(25 * late / len(history)) if history else 0),
            )
            status = r["status"]
            if r.get("bank_hold"):
                reason, action, rank = (
                    "Statement evidence",
                    "Verify incoming payment",
                    100,
                )
            elif status == "Dispute":
                reason, action, rank = "Disputed charges", "Escalate to billing", 95
            elif r.get("document") or r.get("credits") or status in ("Match", "Review"):
                reason, action, rank = (
                    "Evidence needs review",
                    "Check records with accounting",
                    90,
                )
            elif missed:
                reason, action, rank = (
                    "Promised date passed",
                    "Recheck balance and contact history",
                    85,
                )
            elif r.get("feedback"):
                reason, action, rank = "Changes requested", "Revise returned draft", 80
            elif r.get("submitted") and status == "Draft":
                reason, action, rank = "Awaiting approval", "Review submitted text", 75
            elif status == "Promise":
                reason, action, rank = "Payment promised", "Confirm a check date", 70
            elif status in ("Scheduled", "Outbox", "Sent", "Sending"):
                reason, action, rank = status, "Monitor balance", 0
            else:
                reason, action, rank = (
                    "Unanswered" if not r["reply"] else "New reply",
                    "Review draft" if status == "Draft" else "Analyze invoice",
                    40,
                )
            evidence = linked[key]
            checks = [f"{days} days overdue · {r['currency']} {r['amount']} open"]
            preview = ""
            if evidence:
                checks.extend(
                    f"{e['transaction']} · {e['kind']} · {e['currency']} {e['amount']} on {e['date']}"
                    for e in evidence
                )
                if all(
                    e.get("decision") == "accept"
                    and e["kind"] in ("Exact", "Split", "Partial")
                    for e in evidence
                ):
                    action = "Confirm posting with accounting"
                    preview = (
                        f"Vielen Dank für Ihre Nachricht zu {r['ref']}. Unsere Buchhaltung prüft die Zuordnung der Zahlung."
                        if client.get("language") == "DE"
                        else f"Thank you for your message regarding {r['ref']}. Our accounts team is checking how the payment should be allocated."
                    )
            elif (
                status == "Review"
                and r.get("runs")
                and r["runs"][-1]["tool"] == "lookup_payment"
                and not r.get("document")
                and not r.get("credits")
            ):
                checks.append(
                    "No linked bank entry or posted credit in the available records."
                )
                action = "Request transfer details and keep reminders on hold"
                preview = (
                    f"Bitte teilen Sie uns für die Rechnung {r['ref']} das Überweisungsdatum und den Verwendungszweck mit. Vielen Dank."
                    if client.get("language") == "DE"
                    else f"Could you share the transfer date and payment reference for {r['ref']} so we can check our records? Thank you."
                )
            if r.get("credits"):
                checks.append(
                    f"{len(r['credits'])} potential posted credits · verify in Odoo"
                )
            if r.get("document"):
                checks.append("Document attached · verify independently")
            if missed:
                checks.append("Still overdue after " + r["missed"])
            queue.append(
                dict(
                    key=key,
                    customer=ref,
                    reason=reason,
                    checks=checks,
                    preview=preview,
                    action=action,
                    rank=rank,
                    days=days,
                    risk=score,
                    late=late,
                    samples=len(history),
                    missed=missed,
                )
            )
        return dict(
            queue=sorted(queue, key=lambda x: (-x["rank"], -x["risk"], x["key"])),
            customers=clients,
        )


def forecast(s):
    with tracer.start_as_current_span("cash.scenarios"):
        groups = {}
        for x in s["queue"]:
            r = s["rows"][x["key"]]
            group = groups.setdefault(
                (scope(r), r["currency"]),
                dict(
                    company=scope(r),
                    currency=r["currency"],
                    total=Decimal(0),
                    held=Decimal(0),
                    assumed=0,
                    bands=[Decimal(0)] * 3,
                ),
            )
            amount = money(r["amount"])
            group["total"] += amount
            if x["rank"] >= 85 or x["missed"] or r["status"] == "Sending":
                group["held"] += amount
                continue
            past = s["customers"][x["customer"]].get("history", [])
            if r.get("followup") and r["status"] == "Scheduled":
                delay = max(0, (date.fromisoformat(r["followup"]) - s["today"]).days)
            elif len(past) >= 3:
                delay = max(1, median(h["days"] for h in past) - x["days"])
            else:
                delay = 45
                group["assumed"] += 1
            for i, horizon in enumerate((30, 60, 90)):
                if delay <= horizon:
                    group["bands"][i] += amount
        return dict(
            forecast=[
                dict(
                    g,
                    total=str(g["total"]),
                    held=str(g["held"]),
                    bands=list(map(str, g["bands"])),
                )
                for g in groups.values()
            ]
        )


def team():
    graph = StateGraph(Team)
    prev = START
    for node in [reconcile, prioritize, forecast]:
        graph.add_node(node.__name__, node)
        graph.add_edge(prev, node.__name__)
        prev = node.__name__
    graph.add_edge(prev, END)
    return graph.compile()


graph = team()


def report(rows, desk, today):
    with tracer.start_as_current_span("financeflow.briefing"):
        result = graph.invoke(dict(rows=rows, desk=desk, today=today))
    history = [
        payment for mem in desk["memory"].values() for payment in mem.get("history", [])
    ]
    return dict(
        performance=dict(
            count=len(history),
            on_time=sum(h["days"] <= 0 for h in history),
            median=median(h["days"] for h in history) if history else None,
            closed=sum(r["status"] == "Closed" for r in rows.values()),
        ),
        timings=timings.snapshot(),
        version=desk["version"],
        days=desk["days"],
        events=desk["events"][-60:],
        mail=desk["mail"],
        policies=desk["policies"],
        **{k: result[k] for k in ("queue", "matches", "customers", "forecast")},
    )


def capture(db, rows, today, desk=None, force=False):
    desk = desk or load(db)
    if not force and desk["days"] and desk["days"][-1]["day"] == str(today):
        return
    start = datetime.now().astimezone()
    result = report(rows, desk, today)
    now = datetime.now().astimezone()
    desk["days"] = [d for d in desk["days"] if d["day"] != str(today)][-89:] + [
        dict(
            day=str(today),
            at=now.isoformat(timespec="seconds"),
            ms=round((now - start).total_seconds() * 1000, 1),
            forecast=result["forecast"],
            count=len(result["queue"]),
            missed=sum(x["missed"] for x in result["queue"]),
            tasks=[
                dict(key=x["key"], action=x["action"], reason=x["reason"])
                for x in result["queue"][:10]
            ],
        )
    ]
    store(db, desk)


def clean(value, limit=500):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise ValueError("Invalid input")
    return value.strip()


def mutate(db, rows, data, actor, today, source, save):
    desk = load(db)
    if data["revision"] != desk["version"]:
        raise ValueError("Refresh operations")
    cmd = data["action"]
    key = data.get("id", "")
    r = rows.get(key)
    detail = clean(key, 100) if key else ""
    if cmd == "statement":
        company = data["company"]
        if company not in {scope(x) for x in rows.values()}:
            raise ValueError("Unknown company")
        added = parse_statement(clean(data["csv"], 50000), company, today, desk["bank"])
        for tx in added:
            tx["importer"] = actor
        desk["bank"].extend(added)
        detail = f"{len(added)} payments · company {company}"
    elif cmd == "decision":
        idx = data["index"]
        if type(idx) is not int or not 0 <= idx < len(desk["bank"]):
            raise ValueError("Invalid transaction")
        tx = desk["bank"][idx]
        item = candidates(rows, desk["bank"])[idx]
        if (
            not r
            or key != item["key"]
            or data["version"] != r["version"]
            or data["decision"] not in ("accept", "dismiss")
            or tx.get("decision") == "dismiss"
            or ((COMPANY or actor != "local") and actor == tx["importer"])
        ):
            raise ValueError("Independent review required")
        if (
            tx.get("decision") == "accept"
            and item["kind"] != "Recheck"
            and data["decision"] == "accept"
        ):
            raise ValueError("Already reviewed")
        if data["decision"] == "accept" and item["kind"] not in (
            "Partial",
            "Exact",
            "Split",
            "Recheck",
        ):
            raise ValueError("Manual check required")
        if data["decision"] == "accept" and (
            money(item["remaining"]) < 0
            or r.get("credits")
            or r.get("document")
            or r["status"] == "Dispute"
        ):
            raise ValueError("Conflicting evidence")
        tx.update(
            decision=data["decision"],
            reviewer=actor,
            basis=[
                key,
                r["version"],
                str(money(r["amount"]) - money(item["remaining"])),
            ],
            comment=clean(data["comment"]),
        )
        detail = f"{tx['transaction']} · {tx['decision']}"
    elif cmd in ("memory", "preference", "payment_history"):
        if not r:
            raise ValueError("Unknown invoice")
        mem = desk["memory"].setdefault(customer(r), {})
        if cmd == "memory":
            mem.setdefault("notes", []).append(
                dict(text=clean(data["text"]), actor=actor, day=str(today))
            )
        elif cmd == "preference":
            if data["language"] not in ("DE", "EN"):
                raise ValueError("Unknown language")
            mem["language"] = data["language"]
        else:
            due = date.fromisoformat(data["due"])
            paid = date.fromisoformat(data["paid"])
            history = mem.setdefault("history", [])
            ref = clean(data["reference"], 80)
            if paid > today or any(h["ref"] == ref for h in history):
                raise ValueError("Future or duplicate payment")
            history.append(
                dict(ref=ref, paid=str(paid), due=str(due), days=(paid - due).days)
            )
    elif cmd == "policy":
        if len(desk["policies"]) >= 30:
            raise ValueError("Policy library full")
        desk["policies"].append(
            dict(
                text=clean(data["text"], 1200),
                title=clean(data["title"], 80),
                actor=actor,
            )
        )
    elif cmd == "automation" and source == "odoo" and actor == "local":
        desk["mail"] = data["enabled"] is True
        detail = "Gmail " + ("enabled" if desk["mail"] else "disabled")
    elif cmd != "brief":
        raise ValueError("Invalid operation")
    if cmd in ("statement", "decision"):
        apply_holds(rows, desk, db, save)
    desk["version"] += 1
    desk["events"].append(
        dict(
            at=datetime.now().astimezone().isoformat(timespec="seconds"),
            actor=actor,
            action=cmd,
            detail=detail,
        )
    )
    if cmd == "brief":
        capture(db, rows, today, desk, True)
    else:
        store(db, desk)


def reminder(r, language):
    if language == "DE":
        amount = f"{r['amount']:,.2f}".translate(str.maketrans(".,", ",."))
        due = date.fromisoformat(r["due"]).strftime("%d.%m.%Y")
        return f"Guten Tag {r['client']},\n\nfür die Rechnung {r['ref']} (fällig am {due}) ist laut unseren Unterlagen noch ein Betrag von {amount} {r['currency']} offen. Bitte teilen Sie uns mit, wann wir mit dem Zahlungseingang rechnen können. Falls Sie bereits gezahlt haben, senden Sie uns bitte die Zahlungsreferenz.\n\nVielen Dank und freundliche Grüße\nIhre Buchhaltung"
    return f"Hello {r['client']},\n\nOur records show an outstanding balance of {r['currency']} {r['amount']:,.2f} on {r['ref']}, due {r['due']}. Could you confirm the payment date or share a transfer reference if already paid?\n\nThank you,\nAccounts team"


def learned(row, desk):
    mem = desk["memory"].get(customer(row), {})
    if (
        row["status"] == "Draft"
        and not row.get("submitted")
        and not row.get("feedback")
    ):
        if mem.get("language") == "DE":
            row["note"] = reminder(row, "DE")
            row["trace"].append("German draft · saved customer preference")
        if mem.get("guidance"):
            row["guidance"] = mem["guidance"]


def feedback(db, row, text):
    setup(db)
    desk = load(db)
    desk["memory"].setdefault(customer(row), {})["guidance"] = text
    desk["version"] += 1
    store(db, desk)


def apply_holds(rows, desk, db, save):
    entries = candidates(rows, desk["bank"])
    holds = {
        k for item in entries if item["kind"] != "Dismissed" for k in item["possible"]
    }
    for k, row in rows.items():
        if row["status"] == "Closed":
            continue
        if k in holds and not row.get("bank_hold"):
            row["bank_hold"] = True
            if row["status"] not in ("Dispute", "Sent", "Sending"):
                row.update(
                    status="Review", note="Check bank evidence before any reminder."
                )
                row.pop("submitted", None)
                row.pop("followup", None)
            save(db, k, row, "Bank evidence hold")
        elif (
            row.get("bank_hold")
            and k not in holds
            and all(
                t.get("decision") == "dismiss"
                for t in desk["bank"]
                if t["company"] == scope(row) and t["invoice"] == row["ref"]
            )
        ):
            row.pop("bank_hold")
            if row["status"] == "Review":
                row["note"] = "Payment dismissed. Reassess the invoice."
            save(db, k, row, "Bank hold released for review")
