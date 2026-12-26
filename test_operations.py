import json
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import app
import operations as ops
import knowledge

HEADER = "transaction,date,company,customer,invoice,currency,amount\n"


def payment(amount="500", tx="TX100", company="demo", name="Juniper Studio"):
    return f"{tx},2024-01-01,{company},{name},INV-101,USD,{amount}\n"


class Desk(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for obj, key, value in [
            (app, "DB", Path(tmp.name) / "cases.db"),
            (app, "health", {}),
        ]:
            p = patch.object(obj, key, value)
            p.start()
            self.addCleanup(p.stop)
        app.refresh_workspace("demo")
        self.get()

    def get(self):
        self.data = app.payload("demo", {})
        self.d = self.data["desk"]
        self.row = self.data["rows"]["demo101"]

    def act(self, cmd, actor="local", **data):
        app.payload(
            "demo",
            dict(
                id="demo101",
                action=cmd,
                version=self.row["version"],
                revision=self.d["version"],
                **data,
            ),
            actor,
        )
        self.get()

    def statement(self, rows, actor="local"):
        self.act("statement", actor, company="demo", csv=HEADER + rows)

    def test_partial_split_and_hold(self):
        self.act("run", reply="")
        self.act("approve")
        self.statement(payment(), "analyst")
        self.assertEqual(self.row["status"], "Review")
        self.assertEqual(self.d["matches"][0]["remaining"], "1950.00")
        self.act("run", reply="")
        self.assertEqual(self.row["status"], "Review")
        with self.assertRaises(ValueError):
            self.act("approve")
        with self.assertRaises(ValueError):
            self.act("decision", "analyst", index=0, decision="accept", comment="Check")
        self.act("decision", "reviewer", index=0, decision="accept", comment="Checked")
        self.statement(payment("1950", "TX101"))
        self.assertEqual([x["kind"] for x in self.d["matches"]], ["Recheck", "Split"])
        self.assertEqual(self.row["amount"], 2450)
        self.assertEqual(self.d["forecast"][0]["held"], "2450")

    def test_invalid_batch(self):
        for bad in [
            payment("0"),
            payment("-2"),
            payment("100", "TX200", "2"),
            payment("1.234"),
            payment("NaN"),
            payment("500") + payment("501"),
        ]:
            with self.assertRaises(ValueError):
                self.statement(bad)
        self.get()
        self.assertFalse(self.d["matches"])
        self.statement(payment("2450"))
        with self.assertRaises(ValueError):
            self.statement(payment("2450"))
        self.assertEqual(self.d["matches"][0]["kind"], "Exact")
        self.act("decision", index=0, decision="dismiss", comment="Wrong payer")
        self.assertFalse(self.row.get("bank_hold"))
        self.assertEqual(self.row["status"], "Review")

    def test_excess_and_stale(self):
        self.statement(payment("2500"))
        self.assertEqual(self.d["matches"][0]["kind"], "Excess")
        with self.assertRaises(ValueError):
            self.act("decision", index=0, decision="accept", comment="No")
        with self.assertRaises(ValueError):
            app.payload("demo", dict(action="brief", revision=0))

    def test_ambiguous(self):
        rows = dict(one=self.row, two=dict(self.row, key="999"))
        entries = ops.parse_statement(HEADER + payment(), "demo", date.today(), [])
        self.assertEqual(ops.candidates(rows, entries)[0]["kind"], "Ambiguous")
        rows["two"]["company"] = "2"
        self.assertEqual(ops.candidates(rows, entries)[0]["key"], "one")
        rows["one"]["currency"] = "EUR"
        self.assertEqual(ops.candidates(rows, entries)[0]["kind"], "Unmatched")

    def test_history(self):
        self.act("memory", text="Use German")
        self.act("preference", language="DE")
        self.act("run", reply="")
        self.assertIn("Guten Tag", self.row["note"])
        for i in range(3):
            self.act(
                "payment_history",
                reference=f"INV-{i}",
                due="2024-01-01",
                paid="2024-01-08",
            )
        self.assertEqual(self.d["forecast"][0]["bands"][0], "2450")
        self.assertEqual(self.d["queue"][0]["late"], 3)
        self.assertNotEqual(
            ops.customer(dict(self.row, company="1", partner="1")),
            ops.customer(dict(self.row, company="2", partner="1")),
        )

    def test_daily(self):
        with patch.object(
            app, "investigate", return_value=("Review", "Verify", ["Checked"])
        ) as mock:
            app.morning("demo")
            app.morning("demo")
            self.assertEqual(mock.call_count, 5)
        self.get()
        self.assertEqual(len(self.d["days"]), 1)
        self.assertEqual(self.d["forecast"][0]["held"], "9080")
        self.assertEqual(len(self.d["events"]), 1)

    def test_missed(self):
        yesterday = str(date.today() - timedelta(days=1))
        row = dict(self.row, missed=yesterday)
        out = ops.report(
            {"demo101": row},
            dict(
                memory={},
                events=[],
                days=[],
                bank=[],
                policies=[],
                mail=False,
                version=0,
            ),
            date.today(),
        )
        self.assertTrue(out["queue"][0]["missed"])
        self.assertEqual(out["forecast"][0]["bands"], ["0"] * 3)

    def test_german(self):
        for reply, status in [
            ("Wir haben bereits bezahlt", "Review"),
            ("Der Betrag ist falsch", "Dispute"),
            ("Wir zahlen am Freitag", "Promise"),
        ]:
            r = dict(self.row, reply=reply)
            self.assertEqual(app.investigate(r, lambda _: None)[0], status)
            self.assertEqual(r["runs"][-1]["engine"], "Rules")

    def test_policy(self):
        with (
            patch("knowledge.rank", return_value=([1, 0, 2], "fixture")),
            patch(
                "knowledge.ollama", return_value={"response": json.dumps({"source": 3})}
            ),
        ):
            self.assertEqual(
                knowledge.answer(self.d, "What about partial payments?", "test")[
                    "choice"
                ],
                1,
            )

    def test_receipt_response(self):
        self.statement(payment("2450"))
        self.act("decision", index=0, decision="accept", comment="Checked")
        self.assertIn("checking", self.d["queue"][0]["preview"])
        self.assertEqual(self.row["status"], "Review")

    def test_mail_opt_in(self):
        with (
            patch("app.snapshot", return_value=[]),
            patch("app.gmail") as gmail,
            patch("app.sync_mail", return_value=0) as sync,
        ):
            app.refresh_workspace("odoo")
            app.morning("odoo")
            gmail.assert_not_called()
            self.assertFalse(app.payload("odoo", {})["desk"]["mail"])
            app.payload("odoo", dict(action="automation", revision=0, enabled=True))
            with patch.object(
                app, "TODAY", return_value=date.today() + timedelta(days=1)
            ):
                app.morning("odoo")
                app.morning("odoo")
            gmail.assert_called_once_with(interactive=False)
            sync.assert_called_once()

    def test_document(self):
        import io
        from reportlab.pdfgen.canvas import Canvas
        from integrations import extract

        buf = io.BytesIO()
        pdf = Canvas(buf)
        pdf.drawString(
            40, 710, "Gutschrift RE-201 / 15.11.2026 Referenz: TX441 1.080,35 EUR"
        )
        pdf.save()
        evidence = extract(buf.getvalue())
        self.assertEqual(evidence["kind"], "Credit note")
        self.assertEqual(evidence["transaction"], "TX441")
        self.assertEqual(evidence["amount"], "1.080,35 EUR")

    def test_receipt_amount_boundaries(self):
        import io
        from reportlab.pdfgen.canvas import Canvas
        from integrations import extract

        for items, expected in [
            (["USD 450.25"], "USD 450.25"),
            (["USD 450.25", "USD 300.00"], None),
        ]:
            buf = io.BytesIO()
            pdf = Canvas(buf)
            for i, text in enumerate(["Receipt INV-101", "Reference TX441", *items]):
                pdf.drawString(40, 710 - 20 * i, text)
            pdf.save()
            result = extract(buf.getvalue())
            self.assertEqual(result["transaction"], "TX441")
            self.assertEqual(result["amount"], expected)
