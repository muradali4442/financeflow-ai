"""Leased PostgreSQL work queue. No mail delivery or ledger mutations."""

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

import assistant
import storage
from access import DIRECTORY


def schedule(conn):
    conn.execute("UPDATE runtime SET heartbeat=now()")
    due = conn.execute("""UPDATE runtime SET next_check=now()+interval '60 seconds'
        WHERE active AND next_check<=now() RETURNING id""").fetchone()
    if due:
        conn.execute(
            "INSERT INTO jobs(kind,actor) VALUES('refresh','scheduler') ON CONFLICT DO NOTHING"
        )
    conn.execute("DELETE FROM jobs WHERE finished < now()-interval '7 days'")


def enqueue(conn, actor, plan):
    conn.execute(
        """INSERT INTO jobs(kind,actor,plan) VALUES('investigation',%s,%s)
        ON CONFLICT(actor,plan) DO NOTHING""",
        (actor, plan),
    )
    return status(conn, actor, plan)


def status(conn, actor, plan):
    row = conn.execute(
        "SELECT id,status,attempts,error FROM jobs WHERE actor=%s AND plan=%s",
        (actor, plan),
    ).fetchone()
    if not row:
        return None
    return dict(job=row[0], state=row[1], attempts=row[2], error=row[3])


def claim(conn):
    conn.execute("""UPDATE jobs SET status='failed',finished=now(),error='Worker stopped repeatedly'
        WHERE status='running' AND lease<=now() AND attempts>=3""")
    return conn.execute(
        """WITH candidate AS (
        SELECT id FROM jobs WHERE (status='queued' AND available<=now())
          OR (status='running' AND lease<=now() AND attempts<3)
        ORDER BY available,id FOR UPDATE SKIP LOCKED LIMIT 1)
        UPDATE jobs j SET status='running',attempts=attempts+1,token=%s,
            lease=now()+interval '30 seconds',error=NULL
        FROM candidate WHERE j.id=candidate.id
        RETURNING j.id,j.token,j.kind,j.actor,j.plan,j.attempts""",
        (uuid4(),),
    ).fetchone()


def finish(conn, job, error=None, permanent=False):
    key, token, _, _, _, attempt = job
    state = (
        "done" if not error else ("failed" if permanent or attempt >= 3 else "queued")
    )
    return conn.execute(
        """UPDATE jobs SET status=%s,token=NULL,lease=NULL,error=%s,
        finished=CASE WHEN %s='queued' THEN NULL ELSE now() END,
        available=now()+%s*interval '1 second'
        WHERE id=%s AND token=%s AND status='running'""",
        (state, error, state, 5 * 2 ** (attempt - 1), key, token),
    ).rowcount


def metrics(conn):
    row = conn.execute("""SELECT last_check,failed,heartbeat>now()-interval '35 seconds',
        (SELECT count(*) FROM jobs WHERE status IN ('queued','running')),
        (SELECT count(*) FROM jobs WHERE status='failed' AND finished>now()-interval '24 hours')
        ,(SELECT count(*) FROM jobs WHERE kind='investigation' AND status='done' AND finished>now()-interval '24 hours'),
        (SELECT round(avg(extract(epoch from finished-created)),1)::float FROM jobs WHERE kind='investigation' AND status='done' AND finished>now()-interval '24 hours'),
        (SELECT count(*) FROM jobs WHERE attempts>1 AND created>now()-interval '24 hours')
        FROM runtime""").fetchone()
    return dict(
        checked=row[0].isoformat() if row[0] else None,
        failed=row[1],
        online=bool(row[2]),
        pending=row[3],
        failures=row[4],
        completed=row[5],
        seconds=row[6],
        retried=row[7],
        backend="PostgreSQL",
    )


def heartbeat(stop, source, job):
    while not stop.wait(8):
        try:
            with storage.pg(DIRECTORY, source) as conn:
                conn.execute("UPDATE runtime SET heartbeat=now()")
                if not conn.execute(
                    "UPDATE jobs SET lease=now()+interval '30 seconds' WHERE id=%s AND token=%s",
                    job[:2],
                ).rowcount:
                    return
        except Exception:
            logging.warning("Heartbeat unavailable")


def perform(source, job):
    import app

    _, _, kind, actor, plan, _ = job
    if kind == "refresh":
        app.refresh_workspace(source)
        app.morning(source)
    elif kind == "investigation":
        with storage.pg(DIRECTORY, source) as conn:
            db = storage.Postgres(conn)
            if "results" in assistant.get(db, plan, actor):
                return
            if source == "odoo":
                app.refresh_workspace(source)
            assistant.execute(db, plan, actor, app.read, app.investigate)
    else:
        raise ValueError("Invalid job type")


def once(source):
    with storage.pg(DIRECTORY, source) as conn:
        schedule(conn)
    with storage.pg(DIRECTORY, source) as conn:
        job = claim(conn)
    if not job:
        return
    stop = threading.Event()
    thread = threading.Thread(target=heartbeat, args=(stop, source, job), daemon=True)
    thread.start()
    error = None
    permanent = False
    try:
        perform(source, job)
    except assistant.PlanError as exc:
        error = str(exc)
        permanent = True
    except Exception as exc:
        logging.warning("Job %s %s failed: %s", source, job[0], type(exc).__name__)
        error = "Temporary service failure"
    finally:
        stop.set()
        thread.join(timeout=5)
    with storage.pg(DIRECTORY, source) as conn:
        finish(conn, job, error, permanent)


def serve(source):
    while True:
        try:
            once(source)
        except Exception as exc:
            logging.warning("Worker %s unavailable: %s", source, type(exc).__name__)
        time.sleep(2)


def supervise():
    # Keep one worker child alive while the local dashboard is running.
    while True:
        try:
            child = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), str(os.getpid())]
            )
            child.wait()
        except OSError:
            logging.warning("Could not start worker")
        time.sleep(3)


if __name__ == "__main__":
    if not storage.enabled(DIRECTORY / "odoo.db"):
        raise SystemExit("Activate PostgreSQL first")
    parent = int(sys.argv[1]) if len(sys.argv) > 1 else None
    threads = [
        threading.Thread(target=serve, args=(source,), daemon=True)
        for source in storage.sources()
    ]
    for thread in threads:
        thread.start()
    while (parent is None or os.getppid() == parent) and all(
        t.is_alive() for t in threads
    ):
        time.sleep(1)
