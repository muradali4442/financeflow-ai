"""FinanceFlow store. Explicit local cutover, no fallback on PostgreSQL errors."""

import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg import sql

from access import COMPANY, DIRECTORY

TABLES = {
    "operations": "id text primary key, body text not null",
    "cases": "id text primary key, body text not null",
    "investigations": "id text primary key, actor text not null, body text not null",
    "audit": "at text, actor text, action text, case_id text, version integer",
}
FILES = {"demo": "cases.db", "odoo": "odoo.db"}


def schema(source):
    if source not in FILES or COMPANY and source != "odoo":
        raise ValueError("Invalid workspace")
    return "flow_" + source + ("_" + COMPANY if COMPANY else "")


def enabled(path):
    return (path.parent / "postgres.active").exists()


def pg(root, source):
    config = json.loads((root / "postgres.json").read_text())
    return psycopg.connect(
        **config,
        connect_timeout=4,
        options=f"-c search_path={schema(source)} -c lock_timeout=15000 -c idle_in_transaction_session_timeout=300000",
    )


class Postgres:
    def __init__(self, conn):
        self.conn = conn

    def execute(self, query, params=()):
        # Only internal, static qmark statements. All values remain driver-bound.
        return self.conn.execute(query.replace("?", "%s"), params)

    def commit(self):
        self.conn.commit()


def write_lock(db):
    if isinstance(db, Postgres):
        db.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema())::bigint)")
    elif not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")


@contextmanager
def connect(path, readonly=False):
    if enabled(path):
        source = {v: k for k, v in FILES.items()}[path.name]
        with pg(path.parent, source) as conn:
            if readonly:
                conn.execute("SET TRANSACTION READ ONLY")
            yield Postgres(conn)
    else:
        db = (
            sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            if readonly
            else sqlite3.connect(path)
        )
        try:
            with db:
                yield db
        finally:
            db.close()


def init(root):
    """Provision a non-superuser owner for the dedicated local container."""
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    env = dict(
        line.split("=", 1)
        for line in (root / "storage.env").read_text().splitlines()
        if "=" in line
    )
    cfg = dict(
        host="127.0.0.1",
        port=int(env.get("FLOW_PG_PORT", 55438)),
        dbname="financeflow",
        user="flow_app",
        password=secrets.token_hex(32),
    )
    dest = root / "postgres.json"
    if dest.exists():
        raise ValueError("Configuration already exists")
    with psycopg.connect(
        **dict(cfg, user="postgres", password=env["FLOW_PG_PASSWORD"])
    ) as admin:
        admin.execute(
            sql.SQL("CREATE ROLE flow_app LOGIN PASSWORD {}").format(
                sql.Literal(cfg["password"])
            )
        )
        admin.execute("GRANT CREATE ON DATABASE financeflow TO flow_app")
        private_write(dest, json.dumps(cfg))


def private_write(dest, text):
    with os.fdopen(
        os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as f:
        f.write(text)


def create_tables(conn, source):
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema(source))))
    conn.execute(
        sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(schema(source)))
    )
    for name, definition in TABLES.items():
        extra = (
            ", rowid bigint GENERATED ALWAYS AS IDENTITY"
            if name not in ("cases", "operations")
            else ""
        )
        conn.execute(f"CREATE TABLE {name} ({definition}{extra})")
    conn.execute("""CREATE TABLE runtime(
        id int PRIMARY KEY CHECK(id=1), active boolean NOT NULL DEFAULT false,
        last_check timestamptz, failed boolean NOT NULL DEFAULT false,
        heartbeat timestamptz, next_check timestamptz DEFAULT now())""")
    conn.execute("INSERT INTO runtime(id) VALUES(1)")
    conn.execute("""CREATE TABLE jobs(
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        kind text NOT NULL CHECK(kind IN ('refresh','investigation')),
        actor text NOT NULL, plan text, status text NOT NULL DEFAULT 'queued'
        CHECK(status IN ('queued','running','done','failed')),
        attempts integer NOT NULL DEFAULT 0, available timestamptz NOT NULL DEFAULT now(),
        lease timestamptz, token uuid, error text, created timestamptz NOT NULL DEFAULT now(),
        finished timestamptz, UNIQUE(actor,plan))""")
    conn.execute(
        "CREATE UNIQUE INDEX one_refresh ON jobs(kind) WHERE kind='refresh' AND status IN ('queued','running')"
    )
    conn.execute(
        "CREATE INDEX ready_jobs ON jobs(available,id) WHERE status IN ('queued','running')"
    )


def records(db, table):
    fields = ",".join(col.split()[0] for col in TABLES[table].split(","))
    order = "id" if table in ("cases", "operations") else "rowid"
    return db.execute(f"SELECT {fields} FROM {table} ORDER BY {order}").fetchall()


def sources():
    return ["odoo"] if COMPANY else ["odoo", "demo"]


def migrate(root):
    # Both schemas commit together. Existing schemas deliberately abort the import.
    with pg(root, "odoo") as conn:
        for source in sources():
            create_tables(conn, source)
            path = root / FILES[source]
            if not path.exists():
                continue
            with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
                db.execute("BEGIN")
                names = {
                    r[0]
                    for r in db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                if names - set(TABLES):
                    raise ValueError("Unexpected SQLite tables")
                for name in TABLES:
                    if name not in names:
                        continue
                    rows = records(db, name)
                    for row in rows:
                        if (
                            COMPANY
                            and name == "cases"
                            and json.loads(row[1]).get("company") != COMPANY
                        ):
                            raise ValueError("Company mismatch")
                        conn.execute(
                            f"INSERT INTO {name} VALUES ("
                            + ",".join(["%s"] * len(row))
                            + ")",
                            row,
                        )
                    if records(conn, name) != rows:
                        raise ValueError("Import verification failed")
                    print(source, name, len(rows), "verified")
            db.close()


def export(root, destination):
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    for source in sources():
        with pg(root, source) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            if conn.execute(
                "select count(*) from jobs where status in ('queued','running')"
            ).fetchone()[0]:
                raise ValueError("Drain jobs before exporting")
            db = sqlite3.connect(destination / FILES[source])
            with db:
                for name, definition in TABLES.items():
                    db.execute(f"CREATE TABLE {name} ({definition})")
                    rows = records(conn, name)
                    if rows:
                        db.executemany(
                            f"INSERT INTO {name} VALUES ("
                            + ",".join(["?"] * len(rows[0]))
                            + ")",
                            rows,
                        )
                    if records(db, name) != rows:
                        raise ValueError("Export verification failed")
                    print(source, name, len(rows), "verified")
            db.close()


def verify(root):
    for source in sources():
        path = root / FILES[source]
        with pg(root, source) as conn:
            conn.execute("SELECT id FROM runtime").fetchone()
            for name in TABLES:
                old = []
                if path.exists():
                    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
                    try:
                        if db.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                            (name,),
                        ).fetchone():
                            old = records(db, name)
                    finally:
                        db.close()
                if old != records(conn, name):
                    raise ValueError(
                        f"{source}.{name} has changed since migration. Activation cancelled."
                    )
                print(source, name, len(old), "matched")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init", "migrate", "activate", "export"])
    parser.add_argument("--destination", type=Path)
    args = parser.parse_args()
    if args.command == "init":
        init(DIRECTORY)
    elif args.command == "migrate":
        migrate(DIRECTORY)
    elif args.command == "activate":
        verify(DIRECTORY)
        private_write(DIRECTORY / "postgres.active", "1\n")
    elif args.destination:
        export(DIRECTORY, args.destination)
    else:
        parser.error("--destination required")
