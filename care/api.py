"""Synthetic EUR care budgets. No patient information or external payment calls."""

import os
from datetime import datetime
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import create_engine, text

engine = create_engine(os.environ["CARE_DATABASE_URL"], pool_pre_ping=True)
app = FastAPI(title="FinanceFlow | Care budgets", version="1.0")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Terms(Input):
    limit_cents: int = Field(strict=True, gt=0, le=100_000_000, examples=[10000])
    hourly_cents: int = Field(strict=True, gt=0, le=1_000_000, examples=[3000])


class Budget(Terms):
    id: UUID


class Change(Input):
    request_id: UUID
    expected_version: int = Field(strict=True, ge=0, lt=2147483647)
    minutes: int = Field(
        strict=True,
        ge=0,
        le=1440,
        description="Total corrected duration. Zero cancels a prior visit.",
    )


class Entry(BaseModel):
    request_id: UUID
    visit_id: UUID
    version: int
    minutes: int
    charge_cents: int
    delta_cents: int
    remaining_cents: int
    recorded_at: datetime


class Statement(Budget):
    remaining_cents: int
    events: list[Entry]


def get_budget(db, budget_id, lock=False):
    sql = "SELECT * FROM care_budget WHERE id=:b"
    row = (
        db.execute(text(sql + (" FOR UPDATE" if lock else "")), {"b": budget_id})
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Unknown budget")
    return row


@app.post("/budgets", status_code=201)
def create_budget(terms: Terms) -> Budget:
    """Open one fixed-rate envelope for a synthetic care recipient."""
    budget = Budget(id=uuid4(), **terms.model_dump())
    with engine.begin() as db:
        db.execute(
            text("INSERT INTO care_budget VALUES (:id,:limit_cents,:hourly_cents)"),
            budget.model_dump(),
        )
    return budget


@app.get("/budgets/{budget_id}")
def statement(budget_id: UUID) -> Statement:
    with engine.connect() as db:
        b = get_budget(db, budget_id)
        rows = (
            db.execute(
                text("SELECT * FROM care_event WHERE budget_id=:b ORDER BY position"),
                {"b": budget_id},
            )
            .mappings()
            .all()
        )
        return Statement(
            **b,
            remaining_cents=b["limit_cents"] - sum(e["delta_cents"] for e in rows),
            events=rows,
        )


@app.post(
    "/budgets/{budget_id}/visits/{visit_id}",
    responses={
        409: {"description": "Conflicting request, stale edit or insufficient budget"}
    },
)
def record(budget_id: UUID, visit_id: UUID, change: Change) -> Entry:
    """Create at version zero, correct using the latest version, or cancel with zero minutes."""
    args = dict(b=budget_id, v=visit_id, q=change.request_id)
    with engine.begin() as db:
        # Serialize only writers spending the same budget. Under READ COMMITTED,
        # later statements see the previous writer's committed events.
        b = get_budget(db, budget_id, lock=True)
        previous = (
            db.execute(
                text("SELECT * FROM care_event WHERE budget_id=:b AND request_id=:q"),
                args,
            )
            .mappings()
            .one_or_none()
        )
        version = change.expected_version + 1
        if previous:
            if (previous["visit_id"], previous["version"], previous["minutes"]) != (
                visit_id,
                version,
                change.minutes,
            ):
                raise HTTPException(
                    409, "Request ID already used for a different change"
                )
            return Entry(**previous)
        last = (
            db.execute(
                text(
                    "SELECT * FROM care_event WHERE budget_id=:b AND visit_id=:v ORDER BY version DESC LIMIT 1"
                ),
                args,
            )
            .mappings()
            .first()
        )
        if change.expected_version != (last["version"] if last else 0):
            raise HTTPException(409, "Visit changed. Reload the statement.")
        if (not last and not change.minutes) or (last and not last["minutes"]):
            raise HTTPException(409, "Only active visits can be corrected or cancelled")
        # Round total to the nearest cent, half up. Never round a signed adjustment.
        charge = (change.minutes * b["hourly_cents"] + 30) // 60
        delta = charge - (last["charge_cents"] if last else 0)
        spent = db.scalar(
            text(
                "SELECT coalesce(sum(delta_cents),0) FROM care_event WHERE budget_id=:b"
            ),
            args,
        )
        remaining = b["limit_cents"] - spent - delta
        if remaining < 0:
            raise HTTPException(409, "Insufficient budget")
        row = (
            db.execute(
                text("""INSERT INTO care_event
          (budget_id,request_id,visit_id,version,minutes,charge_cents,delta_cents,remaining_cents)
          VALUES (:b,:q,:v,:version,:minutes,:charge,:delta,:remaining) RETURNING *"""),
                dict(
                    args,
                    version=version,
                    minutes=change.minutes,
                    charge=charge,
                    delta=delta,
                    remaining=remaining,
                ),
            )
            .mappings()
            .one()
        )
        return Entry(**row)
