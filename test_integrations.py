import base64
import io
import sqlite3
import unittest
from email.message import EmailMessage
from unittest.mock import MagicMock, patch

from reportlab.pdfgen.canvas import Canvas

import app
import integrations
import manage
import odoo


class Integrations(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("create table cases(id text primary key,body text)")
        app.seed(self.db)
        self.db.commit()

    def test_document(self):
        data = io.BytesIO()
        c = Canvas(data)
        c.drawString(20, 650, "Invoice INV-101 USD 2450.00 Reference: TX441")
        c.save()
        app.action(
            self.db,
            dict(
                action="pdf",
                id="demo101",
                version=0,
                file=base64.b64encode(data.getvalue()),
            ),
        )
        row = app.read(self.db)["demo101"]
        self.assertEqual(row["document"]["invoice"], "INV-101")
        self.assertEqual(row["document"]["transaction"], "TX441")
        self.assertEqual(row["status"], "Review")

    def test_inbox(self):
        msg = EmailMessage()
        msg["From"] = "payer@example.org"
        msg["Subject"] = "RE: INV-101"
        msg.set_content("Payment sent")
        for ref, email, expected in [
            ("INV-101", "payer@example.org", "Payment sent"),
            ("INV-10", "payer@example.org", None),
            ("INV-101", "unknown@example.org", None),
        ]:
            self.assertEqual(
                integrations.parse_reply(msg.as_bytes(), dict(ref=ref, email=email)),
                expected,
            )

    def test_inbox_rejects_ambiguous_headers(self):
        row = dict(email="payer@example.org", ref="INV-101")
        for extra in [
            ", other@example.org",
            "\nFrom: other@example.org",
            "\nSubject: INV-102",
        ]:
            raw = f"From: payer@example.org{extra}\nSubject: INV-101\n\nPaid".encode()
            self.assertIsNone(integrations.parse_reply(raw, row))

    def test_reserved_send(self):
        r = app.read(self.db)["demo101"]
        r.update(
            source="odoo",
            email="test@example.org",
            credits=[],
            status="Outbox",
            note="Reminder",
        )
        app.save(self.db, "odoo101", r, "Test")
        self.db.commit()
        api = MagicMock()
        api.send.return_value.execute.return_value = {"id": "sent"}
        with (
            patch("manage.snapshot", return_value=[r]),
            patch("manage.latest", return_value=None),
            patch("builtins.input", return_value="SEND odoo101"),
        ):
            manage.deliver(self.db, api, "odoo101")
            with self.assertRaises(ValueError):
                manage.deliver(self.db, api, "odoo101")
        api.send.assert_called_once()

    def test_due_once(self):
        r = app.read(self.db)["demo101"]
        r.update(status="Scheduled", followup=str(app.TODAY()))
        app.save(self.db, "demo101", r, "test")
        self.db.commit()
        for _ in range(2):
            with self.db:
                app.tick(self.db)
        r = app.read(self.db)["demo101"]
        self.assertEqual(r["status"], "Draft")
        self.assertEqual(r["version"], 2)

    def test_currency(self):
        rows = app.read(self.db)
        rows["demo101"]["currency"] = "EUR"
        self.assertEqual(app.analytics(rows)["EUR"]["bands"], [0, 0, 2450, 0])

    def test_ledger(self):
        r = app.read(self.db)["demo101"]
        self.assertEqual(app.investigate(dict(r, credits=[1]))[0], "Match")
        self.assertEqual(app.investigate(dict(r, credits=[1, 2]))[0], "Review")
        with (
            patch("odoo.snapshot", return_value=[dict(r, credits=[1, 2])]),
            self.assertRaises(ValueError),
        ):
            odoo.reconcile(101, 1)

    def test_refresh(self):
        self.db.execute("delete from cases")
        self.db.commit()
        row = dict(
            key="123",
            ref="INV-123",
            client="Example",
            amount=100,
            due="2025-01-01",
            currency="USD",
            reply="",
            credits=[],
        )
        for snapshot, status in [
            ([row], "Draft"),
            ([dict(row, amount=10)], "Review"),
            ([], "Closed"),
        ]:
            with self.db, patch("app.snapshot", return_value=snapshot):
                app.tick(self.db, True)
            self.assertEqual(app.read(self.db)["odoo123"]["status"], status)
