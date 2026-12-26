"""Optional per-user access for a single-company loopback pilot."""

import base64
import getpass
import hashlib
import hmac
import json
import os
import re
from pathlib import Path

COMPANY = os.getenv("FLOW_COMPANY_ID")
if COMPANY is not None and not re.fullmatch("[1-9][0-9]{0,8}", COMPANY):
    raise ValueError("Invalid FLOW_COMPANY_ID")
DIRECTORY = Path(__file__).parent / "local" / ("company-" + COMPANY if COMPANY else "")
ROLES = {
    "viewer": {"history", "report"},
    "analyst": {
        "history",
        "report",
        "propose",
        "execute",
        "run",
        "statement",
        "memory",
        "preference",
        "payment_history",
        "brief",
        "translate",
        "lookup",
        "submit",
        "schedule",
        "sync",
    },
    "reviewer": {
        "history",
        "report",
        "propose",
        "execute",
        "decision",
        "policy",
        "brief",
        "lookup",
        "approve",
        "return",
        "recall",
        "sync",
    },
}


def derive(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1
    ).hex()


def authenticate(header):
    if not COMPANY:
        return "local", "owner"
    try:
        scheme, encoded = header.split()
        if scheme.lower() != "basic":
            return None
        name, password = base64.b64decode(encoded, validate=True).decode().split(":", 1)
        person = json.loads((DIRECTORY / "users.json").read_text())[name]
        if person["role"] in ROLES and hmac.compare_digest(
            derive(password, person["salt"]), person["hash"]
        ):
            return name, person["role"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("role", nargs="?", choices=[*ROLES, "remove"])
    args = parser.parse_args()
    if not COMPANY or not re.fullmatch("[a-zA-Z0-9_.-]{1,60}", args.name):
        parser.error("Set FLOW_COMPANY_ID and provide a simple account name.")
    DIRECTORY.mkdir(parents=True, mode=0o700, exist_ok=True)
    file = DIRECTORY / "users.json"
    users = json.loads(file.read_text()) if file.exists() else {}
    if args.role is None:
        if args.name != "list":
            parser.error("Provide a role or use access.py list")
        for name, account in sorted(users.items()):
            print(name, account["role"])
        raise SystemExit
    if args.role == "remove":
        users.pop(args.name, None)
    else:
        password = getpass.getpass("Password (16+ characters): ")
        if len(password) < 16 or password != getpass.getpass("Repeat password: "):
            parser.error("Invalid or mismatched passwords")
        salt = os.urandom(16).hex()
        users[args.name] = dict(role=args.role, salt=salt, hash=derive(password, salt))
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(users))
    tmp.chmod(0o600)
    tmp.replace(file)
