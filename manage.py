"""Operator-only actions for the Odoo workspace."""

import argparse
import sqlite3
from datetime import date, timedelta

from app import DB, investigate, read, save
from integrations import gmail, latest, send
from odoo import reconcile, snapshot


def sync(db, api):
    for k, r in read(db).items():
        if r["status"] in ("Closed", "Sending"):
            continue
        incoming = latest(api, r)
        if not incoming or incoming[0] == r.get("message"):
            continue
        r["message"], r["reply"] = incoming
        r.pop("followup", None)
        r["status"], r["note"], events = investigate(r)
        r["trace"] += events
        save(db, k, r, "Gmail reply imported")


def deliver(db, api, key):
    r = read(db)[key]
    if r["status"] != "Outbox" or not r.get("email") or r.get("document"):
        raise ValueError(
            "Requires approved outbox item, recipient and no unresolved PDF"
        )
    print(r["email"], r["ref"], r["note"], sep="\n")
    if input("Confirm with SEND " + key + ": ") != "SEND " + key:
        return
    current = next(x for x in snapshot() if x["key"] == r["key"])
    if (
        any(current[f] != r.get(f) for f in current if f != "reply")
        or current["credits"]
    ):
        raise ValueError("Odoo changed or payment pending")
    incoming = latest(api, r)
    if incoming and incoming[0] != r.get("message"):
        raise ValueError("Import latest reply first")
    r.update(status="Sending")
    save(db, key, r, "Delivery reserved. Verify Sent folder if interrupted.")
    db.commit()
    receipt = send(api, r)
    db.execute("begin immediate")
    current = read(db)[key]
    if current["status"] == "Sending":
        current["status"] = "Sent"
        current["followup"] = str(date.today() + timedelta(days=7))
    save(db, key, current, "Gmail sent " + receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("connect")
    sub.add_parser("sync")
    sub.add_parser("send").add_argument("case")
    rec = sub.add_parser("reconcile")
    rec.add_argument("invoice_id", type=int)
    rec.add_argument("line_id", type=int)
    args = parser.parse_args()
    if args.command == "reconcile":
        reconcile(args.invoice_id, args.line_id)
    else:
        api = gmail()
        if args.command == "connect":
            api.list(userId="me", maxResults=1, fields="resultSizeEstimate").execute()
            print("Gmail API connected. No message content imported or sent.")
            raise SystemExit(0)
        with sqlite3.connect(
            DB.with_name("odoo.db").as_uri() + "?mode=rw", uri=True
        ) as db:
            db.execute("begin immediate")
            if args.command == "sync":
                sync(db, api)
            else:
                deliver(db, api, args.case)
