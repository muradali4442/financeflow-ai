# When a care visit changes after billing

A coordinator records 90 minutes of support at €30/hour. The caregiver corrects it to 60 minutes. The connection drops after the correction commits. What should the retry do?

| Request | Recorded version | Budget movement | Remaining from €100 |
|---|---:|---:|---:|
| Record 90 minutes | 1 | −€45 | €55 |
| Correct to 60 minutes | 2 | +€15 | €70 |
| Retry the same correction | 2 | €0 | €70 |
| Cancel visit | 3 | +€30 | €100 |

This standalone FinanceFlow case study covers the budget check before an invoice. It uses synthetic data, fixed rates and integer euro cents. There is no link to real recipients, Odoo, Gmail, an insurer or payroll. These are illustrative rules, not German reimbursement rules.

## Try it locally

From the repository root, with Docker and Python 3.12 installed, run the following in a fresh shell. Use only a disposable database. The test suite creates synthetic budgets. Downgrading to base removes both tables.

```sh
cd care
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export POSTGRES_PASSWORD=$(python -c 'import secrets; print(secrets.token_hex(18))')
docker run --rm -d --name care-demo -p 127.0.0.1:55432:5432 -e POSTGRES_PASSWORD -e POSTGRES_DB=care_test postgres:17
export CARE_DATABASE_URL="postgresql+psycopg://postgres:${POSTGRES_PASSWORD}@127.0.0.1:55432/care_test"
until docker exec care-demo pg_isready -U postgres -h 127.0.0.1; do sleep 1; done
alembic upgrade head
python -m pytest -q
uvicorn api:app --host 127.0.0.1 --port 8766
```

Open [the interactive API](http://127.0.0.1:8766/docs) or run `care/.venv/bin/python care/demo.py` from the repository root in another terminal. The demo sends four requests and verifies three entries. Stop the server with Ctrl+C and remove the disposable database with `docker stop care-demo`.

## Review the implementation

- [HTTP contract and transaction](api.py). POST /budgets creates an envelope. POST /budgets/{budget_id}/visits/{visit_id} takes a request UUID, expected version and total minutes. Reuse the UUID only for an identical retry. GET /budgets/{budget_id} returns the ordered history and current balance.
- [Schema](migrations/versions/001_budget.py). The application appends events. It retains earlier charges and records signed differences. The rate is fixed. Each revised total is rounded half up before subtracting the previous total. A zero duration cancels the visit permanently.
- [Race tests](test_api.py). Two different €70 visits compete for €100. A PostgreSQL row lock serializes writers for this budget under READ COMMITTED. One succeeds and one gets HTTP 409. Two identical concurrent requests both succeed but produce only one event. An old retry returns the original receipt, so reload the statement for the current balance.
- [Continuous integration](../.github/workflows/tests.yml). A separate PostgreSQL job tests both migration directions and the HTTP endpoints. The receivables dashboard supports SQLite and a separate [PostgreSQL store](../docs/storage.md).

## Operational trade-offs

Treat 409 as a reason to reload and resolve the conflict. Retry an uncertain network outcome with the original request ID. Never retry a budget creation blindly. Only visit changes have idempotency protection.

The full event sum favors simplicity for small budgets. Larger workloads need measured query plans, pagination and possibly a transactionally updated balance. Before handling personal data, add authentication, scoped authorization, actor attribution, retention rules and operational monitoring. Bind only to loopback. No AI model decides charges.

## AI-assisted development

Codex helped translate the scenario into transaction rules and executable tests. The first rounding test failed because the fixture allowed 100 cents but expected a 101-cent charge. The fix raised the fixture limit to 101 and kept the overdraft guard. A separate test checks that over-budget requests leave no entry.
