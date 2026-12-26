"""Run a real reconciliation only inside a new throwaway Compose database."""

import subprocess
import uuid
from unittest.mock import patch

import odoo

FIXTURE = """
assert env.cr.dbname==expected_db
from datetime import date,timedelta
if not env.company.chart_template:
    env['account.chart.template'].try_loading('us',env.company)
partner=env['res.partner'].create(dict(name='FinanceFlow Synthetic Payer'))
bank=env['account.journal'].search([('type','=','bank'),('company_id','=',env.company.id)],limit=1)
method=bank.inbound_payment_method_line_ids[:1]
method.payment_account_id=bank.default_account_id
day=date.today()-timedelta(days=12)
invoice=env['account.move'].create(dict(move_type='out_invoice',partner_id=partner.id,invoice_date=day,invoice_date_due=day,invoice_line_ids=[(0,0,dict(name='Demo',quantity=1,price_unit=713.42,tax_ids=[(5,0,0)]))]))
invoice.action_post()
payment=env['account.payment'].create(dict(payment_type='inbound',partner_type='customer',partner_id=partner.id,amount=invoice.amount_residual,journal_id=bank.id,payment_method_line_id=method.id))
payment.action_post()
print('FIXTURE',invoice.id,invoice.amount_residual,payment.move_id.state)
assert payment.move_id.state=='posted'
env.cr.commit()
"""


def validate():
    db = "flow_test_" + uuid.uuid4().hex[:12]
    command = ["docker", "compose", "exec", "-T", "db"]
    subprocess.run(command + ["createdb", "-U", "odoo", db], check=True)
    try:
        run = ["docker", "compose", "run", "--rm", "-T", "--no-deps", "odoo", "odoo"]
        subprocess.run(
            run + ["-d", db, "-i", "account", "--stop-after-init", "--no-http"],
            check=True,
        )
        subprocess.run(
            run + ["shell", "-d", db, "--no-http"],
            input=f"expected_db={db!r}\n" + FIXTURE,
            text=True,
            check=True,
        )
        with patch.object(odoo, "DATABASE", db):
            (row,) = odoo.snapshot()
            (line,) = row["credits"]
            assert (
                row["client"] == "FinanceFlow Synthetic Payer"
                and row["amount"] == 713.42
            )
            with patch("builtins.input", return_value="cancel"):
                odoo.reconcile(row["key"], line)
            assert odoo.snapshot() == [row]
            phrase = f"APPLY {row['ref']} {row['currency']} {row['amount']} LINE {line}"
            with patch("builtins.input", return_value=phrase):
                odoo.reconcile(row["key"], line)
            assert not odoo.snapshot()
            result = subprocess.check_output(
                command
                + [
                    "psql",
                    "-U",
                    "odoo",
                    "-d",
                    db,
                    "-Atc",
                    f"SELECT m.payment_state='paid' AND m.amount_residual=0 AND l.reconciled AND l.amount_residual=0 FROM account_move m,account_move_line l WHERE m.id={int(row['key'])} AND l.id={int(line)}",
                ],
                text=True,
            )
            assert result.strip() == "t"
            print(
                "PASS: cancellation preserved the balance and approval settled both records."
            )
    finally:
        subprocess.run(command + ["dropdb", "-U", "odoo", db], check=True)


if __name__ == "__main__":
    validate()
