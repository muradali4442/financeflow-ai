"""Submit synthetic visits to the local API and print the resulting statement."""

from uuid import uuid4
import httpx

with httpx.Client(base_url="http://127.0.0.1:8766") as api:
    result = api.post("/budgets", json={"limit_cents": 10000, "hourly_cents": 3000})
    result.raise_for_status()
    budget = "/budgets/" + result.json()["id"]
    visit = budget + "/visits/" + str(uuid4())

    def change(minutes, version):
        return dict(minutes=minutes, expected_version=version, request_id=str(uuid4()))

    correction = change(60, 1)
    for label, body in [
        ("Visit", change(90, 0)),
        ("Correction", correction),
        ("Retry", correction),
        ("Cancellation", change(0, 2)),
    ]:
        response = api.post(visit, json=body)
        response.raise_for_status()
        row = response.json()
        print(
            label, "version", row["version"], "remaining cents", row["remaining_cents"]
        )
    statement = api.get(budget).raise_for_status().json()
    assert len(statement["events"]) == 3 and statement["remaining_cents"] == 10000
    print("Verified three events for four requests", budget)
