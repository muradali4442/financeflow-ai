"""Local Compose adapter. Only the explicit CLI approval path can commit."""

import json
import os
import subprocess
from pathlib import Path

from access import COMPANY, DIRECTORY

ROOT = Path(__file__).parent
DATABASE = "odoo_dev"


def snapshot():
    if os.getenv("FLOW_FEED") or (DIRECTORY / "oidc.json").exists():
        from feed import load

        return load()
    return development_snapshot()


def development_snapshot():
    scope = f"AND m.company_id={int(COMPANY)}" if COMPANY else ""
    query = f"""BEGIN READ ONLY;
    SELECT coalesce(json_agg(r),'[]') FROM (
    SELECT m.id::text AS key,m.company_id::text AS company,m.name AS ref,p.name AS client,p.id::text AS partner,p.email,
    m.amount_residual AS amount,c.name AS currency,m.invoice_date_due AS due,
    '' AS reply,ARRAY(
    SELECT l.id FROM account_move_line l JOIN account_move b ON b.id=l.move_id
    JOIN account_move_line i ON i.move_id=m.id AND i.account_id=l.account_id
    JOIN account_account a ON a.id=i.account_id
    WHERE a.account_type='asset_receivable' AND b.state='posted'
    AND (b.origin_payment_id IS NOT NULL OR b.statement_line_id IS NOT NULL)
    AND l.partner_id=i.partner_id AND b.company_id=m.company_id
    AND l.currency_id=m.currency_id AND m.currency_id=l.company_currency_id
    AND i.amount_residual=m.amount_residual AND l.amount_residual=-m.amount_residual
    ORDER BY l.id) credits
    FROM account_move m JOIN res_partner p ON m.partner_id=p.id
    JOIN res_currency c ON c.id=m.currency_id
    WHERE m.move_type='out_invoice' {scope} AND m.state='posted'
    AND m.amount_residual>0 AND m.invoice_date_due<CURRENT_DATE
    ORDER BY m.invoice_date_due,m.id) r; ROLLBACK;"""
    return json.loads(
        subprocess.check_output(
            [
                "docker",
                "compose",
                "exec",
                "-T",
                "db",
                "psql",
                "-XAtq",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "odoo",
                "-d",
                DATABASE,
                "-c",
                query,
            ],
            cwd=ROOT,
            timeout=30,
            stdin=subprocess.DEVNULL,
        )
    )


SCRIPT = """
move=env['account.move'].browse(mid)
line=env['account.move.line'].browse(lid)
env.cr.execute("SELECT id FROM account_move_line WHERE move_id=%s OR id=%s ORDER BY id FOR UPDATE NOWAIT",(mid,lid))
env.invalidate_all()
terms=move.line_ids.filtered(lambda l:l.account_id.account_type=='asset_receivable' and not l.reconciled)
if not (move.state=='posted' and move.move_type=='out_invoice' and move.name==ref and move.amount_residual==amount and amount>0
    and len(terms)==1 and terms.amount_residual==amount and line.amount_residual==-amount
    and line.move_id.state=='posted' and (line.move_id.origin_payment_id or line.move_id.statement_line_id)
    and terms.partner_id==line.partner_id and terms.account_id==line.account_id
    and line.company_id==move.company_id and line.currency_id==move.currency_id==move.company_id.currency_id):
    raise ValueError('Payment no longer eligible')
move.js_assign_outstanding_line(lid)
if move.amount_residual or not line.reconciled: raise ValueError('Incomplete reconciliation')
env.cr.commit()
print('FLOW_COMMITTED')
"""


def reconcile(key, line):
    row = next(r for r in snapshot() if r["key"] == str(key))
    if row["credits"] != [line]:
        raise ValueError("Expected exactly one eligible payment")
    phrase = f"APPLY {row['ref']} {row['currency']} {row['amount']} LINE {line}"
    print(row["client"], "Verify payer and reference in Odoo before committing.")
    if input("Type " + phrase + " to commit: ") != phrase:
        return
    code = (
        f"mid,lid,ref,amount={int(key), int(line), row['ref'], row['amount']}\n"
        + SCRIPT
    )
    out = subprocess.check_output(
        [
            "docker",
            "compose",
            "run",
            "--rm",
            "-T",
            "--no-deps",
            "odoo",
            "odoo",
            "shell",
            "-d",
            DATABASE,
            "--no-http",
        ],
        input=code,
        text=True,
        cwd=ROOT,
    )
    if "FLOW_COMMITTED" not in out:
        raise RuntimeError("Check Odoo before retrying")
    print("Reconciled. Refresh your snapshot.")
