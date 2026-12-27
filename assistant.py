"""Constrained receivables planner. No external writes or model-authored queries."""

import json
import re
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import storage


class PlanError(ValueError):
    pass


TASKS = {
    "summary": "Summarize outstanding balances",
    "recovery": "Investigate and prioritize follow-ups",
    "draft": "Prepare reminder previews",
    "disputes": "Find disputed invoices",
    "payments": "Review payment claims and credits",
    "promises": "Find promises to pay",
}
FILTERS = {"all", "selected", "review", "unanswered"}
STEPS = {
    "summary": ["Group balances by currency"],
    "recovery": [
        "Check credits and existing replies",
        "Prioritize exceptions and preview eligible drafts",
    ],
    "draft": ["Check holds, credits and replies", "Preview only eligible reminders"],
    "disputes": ["Check saved disputes and classify replies"],
    "payments": ["Check posted credits and payment claims"],
    "promises": ["Check replies and scheduled promises"],
}


def now():
    return datetime.now(timezone.utc)


def classify(goal, model):
    schema = {
        "type": "object",
        "properties": {
            "task": {"type": "string", "enum": [*TASKS, "unsupported"]},
            "scope": {"type": "string", "enum": sorted(FILTERS)},
        },
        "required": ["task", "scope"],
        "additionalProperties": False,
    }
    prompt = (
        """Classify a finance request. Choose summary for balances or totals, recovery for an investigation or collection plan, draft for reminders, disputes for billing complaints, payments for transfers, promises for promised payments. For other tasks choose unsupported. Scope is all unless explicitly this invoice (selected), needs review (review) or no response (unanswered). Input: """
        + json.dumps(goal)
    )
    data = dict(
        model=model,
        stream=False,
        options={"temperature": 0, "num_predict": 70},
        format=schema,
        prompt=prompt,
    )
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/generate",
        json.dumps(data).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(json.load(resp)["response"])


def interpret(goal, model):
    text = goal.lower()
    if re.search(
        r"\b(send|email them|delete|approve|post|refund|transfer money|reconcile|pay now|mark .*paid)\b",
        text,
    ):
        raise PlanError(
            "This assistant only investigates and previews. No account or email changes are allowed."
        )
    rules = [
        ("recovery", "recovery|prioriti[sz]|investigat|collection plan"),
        ("draft", "remind|draft"),
        ("disputes", "disput|complaint"),
        ("promises", "promis"),
        ("payments", "payment|credit|transfer"),
        ("summary", "summar|total|balance|overdue|outstanding|how much"),
    ]
    hint = next((k for k, p in rules if re.search(p, text)), None)
    proposed_scope = None
    try:
        prediction = classify(goal, model)
        if prediction["task"] not in TASKS or prediction["scope"] not in FILTERS:
            raise ValueError()
        proposed_scope = prediction["scope"]
        task = prediction["task"]
        planner = model
    except Exception:
        if not hint:
            raise PlanError(
                "Try asking for a balance, a recovery plan, payment claims or reminder drafts."
            )
        task = hint
        planner = "Rule fallback"
    if hint and hint != task:
        planner += " + intent rule"
        task = hint
    scope = (
        "selected"
        if re.search(r"\b(this|selected|current) invoice", text)
        else "unanswered"
        if re.search("no (reply|response)|unanswered|without (a )?reply", text)
        else "review"
        if re.search("needs? review|review queue", text)
        else "all"
    )
    if (
        scope == "all"
        and proposed_scope in ("selected", "review", "unanswered")
        and not hint
    ):
        scope = proposed_scope
    if proposed_scope and proposed_scope != scope and "intent rule" not in planner:
        planner += " + scope rule"
    if re.search(r"(?<!\d)\d{6,}\s*-?days?", text):
        raise PlanError("Use a threshold from 1 to 36500 days.")
    periods = re.findall(r"(?<!\d)(\d{1,5})\s*-?days?", text)
    if len(periods) > 1 or re.search(
        r"\b(less than|under|between|last|younger|weeks?|months?)\b", text
    ):
        raise PlanError(
            "Use one overdue threshold, e.g. over 14 days. Other date ranges are not supported."
        )
    days = int(periods[0]) if periods else 1
    if periods and re.search(r"(over|more than|older than|>)\s*\d+", text):
        days += 1
    if days > 36500 or days < 1:
        raise PlanError("Invalid overdue threshold.")
    return task, scope, days, planner


def setup(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS investigations(id TEXT PRIMARY KEY, actor TEXT, body TEXT NOT NULL)"
    )


def get(db, key, actor):
    row = db.execute(
        "SELECT body FROM investigations WHERE id=? AND actor=?", (key, actor)
    ).fetchone()
    if not row:
        raise PlanError("Plan unavailable.")
    return json.loads(row[0])


def matches(rows, p):
    result = {}
    today = date.fromisoformat(p["day"])
    for k, r in rows.items():
        if r.get("company", "demo") != p["company"] or r["status"] == "Closed":
            continue
        if p["scope"] == "selected" and k != p["selected"]:
            continue
        if p["scope"] == "review" and r["status"] not in ("Review", "Match", "Dispute"):
            continue
        if p["scope"] == "unanswered" and r["reply"].strip():
            continue
        if (today - date.fromisoformat(r["due"])).days < p["days"]:
            continue
        result[k] = r
    return dict(sorted(result.items(), key=lambda x: (x[1]["due"], x[0])))


def propose(db, data, actor, rows, model):
    goal = data.get("goal", "").strip()
    if not 3 <= len(goal) <= 500:
        raise PlanError("Use 3 to 500 characters.")
    company = data.get("company")
    if not company or not any(
        r.get("company", "demo") == company for r in rows.values()
    ):
        raise PlanError("Choose one company.")
    task, scope, days, planner = interpret(goal, model)
    p = dict(
        id=uuid4().hex,
        goal=goal,
        company=company,
        task=task,
        title=TASKS[task],
        scope=scope,
        days=days,
        selected=data.get("selected") if scope == "selected" else None,
        planner=planner,
        created=now().isoformat(),
        day=str(date.today()),
        steps=[
            "Select overdue invoices",
            *STEPS[task],
            "Verify source versions and totals",
        ],
    )
    subset = matches(rows, p)
    if not subset:
        raise PlanError(
            "No matching open invoices. Check the company, selected invoice or age threshold."
        )
    if len(subset) > 100:
        raise PlanError("Narrow the scope to 100 invoices or fewer.")
    p["versions"] = {k: r["version"] for k, r in subset.items()}
    db.execute(
        "DELETE FROM investigations WHERE actor=? AND rowid NOT IN (SELECT rowid FROM investigations WHERE actor=? ORDER BY rowid DESC LIMIT 99)",
        (actor, actor),
    )
    db.execute(
        "INSERT INTO investigations(id,actor,body) VALUES (?,?,?)",
        (p["id"], actor, json.dumps(p)),
    )
    return p


def inspect_case(r, investigate, task):
    status = r["status"]
    if task == "summary":
        return status, "Recorded balance", None, ["Read balance"]
    if r.get("bank_hold"):
        return "Review", "Verify statement evidence first.", None, ["Bank hold"]
    if r.get("document"):
        return (
            "Review",
            "Document requires human verification.",
            None,
            ["Evidence hold"],
        )
    if status in (
        "Sending",
        "Sent",
        "Outbox",
        "Scheduled",
        "Dispute",
        "Promise",
        "Match",
        "Review",
    ) and not r.get("credits"):
        return (
            status,
            "Preserve current workflow. Review case before further action.",
            None,
            ["Existing status: " + status],
        )
    outcome, note, trace = investigate(r)
    if outcome == "Draft":
        if task in ("draft", "recovery"):
            return (
                outcome,
                "Review reminder before approval.",
                r["note"] if status == "Draft" else note,
                trace,
            )
        return outcome, "No customer response on file.", None, trace
    return outcome, note, None, trace


def execute(db, key, actor, read, investigate):
    p = get(db, key, actor)
    if "results" in p:
        return p
    if now() - datetime.fromisoformat(p["created"]) > timedelta(minutes=10) or p[
        "day"
    ] != str(date.today()):
        raise PlanError("Plan expired. Create a new plan.")

    def verify():
        rows = matches(read(db), p)
        if {k: r["version"] for k, r in rows.items()} != p["versions"]:
            raise PlanError("Invoices changed. Create a new plan.")
        return rows

    start = time.monotonic()
    subset = verify()
    found = []
    sums = {}
    filters = {
        "disputes": {"Dispute"},
        "payments": {"Review", "Match"},
        "promises": {"Promise", "Scheduled"},
    }
    for k, r in subset.items():
        if time.monotonic() - start > 120:
            raise PlanError("Time limit reached. Try a smaller scope.")
        status, note, draft, trace = inspect_case(r, investigate, p["task"])
        if (
            p["task"] == "payments"
            and status == "Review"
            and not r.get("credits")
            and not any("lookup_payment" in t for t in trace + r.get("trace", []))
        ):
            continue
        if status not in filters.get(p["task"], {status}):
            continue
        currency = r["currency"]
        sums[currency] = sums.get(currency, Decimal(0)) + Decimal(str(r["amount"]))
        found.append(
            dict(
                key=k,
                ref=r["ref"],
                status=status,
                amount=r["amount"],
                currency=currency,
                days=(date.fromisoformat(p["day"]) - date.fromisoformat(r["due"])).days,
                note=note,
                draft=draft,
                trace=trace,
            )
        )
    if p["task"] == "recovery":
        found.sort(key=lambda i: i["status"] not in ("Dispute", "Review", "Match"))
    if time.monotonic() - start > 120 or p["day"] != str(date.today()):
        raise PlanError("Investigation expired. Try a smaller scope.")
    storage.write_lock(db)
    verify()
    persisted = get(db, key, actor)
    if "results" in persisted:
        return persisted
    p.update(
        results=found,
        totals={c: str(n) for c, n in sums.items()},
        breakdown={
            status: sum(r["status"] == status for r in found)
            for status in sorted({r["status"] for r in found})
        },
        completed=now().isoformat(),
        ms=round(1000 * (time.monotonic() - start)),
    )
    db.execute(
        "UPDATE investigations SET body=? WHERE id=? AND actor=?",
        (json.dumps(p), key, actor),
    )
    return p
