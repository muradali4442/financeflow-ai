from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from api import app, engine

client = TestClient(app)


@pytest.fixture
def budget():
    assert engine.url.database.endswith("_test")
    response = client.post(
        "/budgets", json={"limit_cents": 10000, "hourly_cents": 3000}
    )
    assert response.status_code == 201
    return "/budgets/" + response.json()["id"]


def change(minutes, version=0):
    return dict(minutes=minutes, expected_version=version, request_id=str(uuid4()))


def visit(budget):
    return budget + "/visits/" + str(uuid4())


def test_history_and_retry(budget):
    path = visit(budget)
    body = change(90)
    first = client.post(path, json=body)
    assert first.json()["remaining_cents"] == 5500
    assert client.post(path, json=change(60, 1)).json()["delta_cents"] == -1500
    assert client.post(path, json=body).json() == first.json()
    assert client.post(path, json=change(10, 1)).status_code == 409
    assert client.post(path, json=dict(body, minutes=30)).status_code == 409
    assert client.post(path, json=change(0, 2)).json()["remaining_cents"] == 10000
    assert client.post(path, json=change(0, 3)).status_code == 409
    assert [r["delta_cents"] for r in client.get(budget).json()["events"]] == [
        4500,
        -1500,
        -3000,
    ]


@pytest.mark.parametrize("retry", [False, True])
def test_race(budget, retry):
    start = Barrier(2)
    first = (visit(budget), change(140))

    def submit(pair):
        start.wait(timeout=5)
        return client.post(pair[0], json=pair[1]).status_code

    with ThreadPoolExecutor(2) as pool:
        results = sorted(
            pool.map(submit, [first, first if retry else (visit(budget), change(140))])
        )
    assert results == ([200, 200] if retry else [200, 409])
    result = client.get(budget).json()
    assert len(result["events"]) == 1 and result["remaining_cents"] == 3000


def test_invalid_and_overrun(budget):
    path = visit(budget)
    for value in [True, -1, 1.5, 1441]:
        assert client.post(path, json=change(value)).status_code == 422
    assert client.post(path, json=change(0)).status_code == 409
    assert client.post(path, json=change(201)).status_code == 409
    assert client.get(budget).json()["events"] == []
    assert client.post(path, json=change(200)).json()["remaining_cents"] == 0


def test_rounding(budget):
    b = client.post("/budgets", json={"limit_cents": 101, "hourly_cents": 3030}).json()
    path = visit("/budgets/" + b["id"])
    assert client.post(path, json=change(1)).json()["charge_cents"] == 51
    assert client.post(path, json=change(2, 1)).json()["delta_cents"] == 50
