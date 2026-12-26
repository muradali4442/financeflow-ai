"""Small local PostgreSQL stores. Authenticated encrypted dumps, no plaintext staging."""

import argparse
import os
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from cryptography.fernet import Fernet
from access import DIRECTORY, COMPANY
from storage import private_write, schema, sources

LIMIT = 64 * 1024 * 1024


def command(*args, body=None):
    project = ["-p", "flow-pilot-" + COMPANY] if COMPANY else []
    cmd = [
        "docker",
        "compose",
        *project,
        "--env-file",
        str(DIRECTORY / "storage.env"),
        "-f",
        str(DIRECTORY.parents[1 if COMPANY else 0] / "compose.storage.yaml"),
        "exec",
        "-T",
        "storage",
        args[0],
        "-U",
        "postgres",
        *args[1:],
    ]
    return subprocess.check_output(cmd, input=body, timeout=180)


def cipher(path):
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError("Protect the key file")
    return Fernet(path.read_bytes())


def create(key):
    box = cipher(key)
    raw = command("pg_dump", "-Fc", "financeflow")
    if len(raw) > LIMIT or not raw.startswith(b"PGDMP"):
        raise ValueError("Expected a PostgreSQL archive under 64 MiB")
    folder = DIRECTORY / "backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ.ffbackup")
    dest = folder / name
    private_write(dest, box.encrypt(raw).decode("ascii"))
    return dest


def drill(key, path):
    raw = cipher(key).decrypt(path.read_bytes())
    db = "verify_" + uuid.uuid4().hex
    command("createdb", db)
    try:
        command("pg_restore", "--exit-on-error", "-d", db, body=raw)
        for source in sources():
            for table in ("cases", "investigations", "audit", "jobs"):
                query = f"SELECT count(*) FROM {schema(source)}.{table}"
                print(
                    source, table, int(command("psql", "-XAtq", "-d", db, "-c", query))
                )
    finally:
        command("dropdb", db)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["keygen", "create", "drill"])
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    if args.action == "keygen":
        args.key.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        private_write(args.key, Fernet.generate_key().decode("ascii"))
    elif args.action == "create":
        print(create(args.key))
    elif args.archive:
        drill(args.key, args.archive)
    else:
        parser.error("--archive required")
