"""New authored fixtures with explicit hold labels, separate from the 144-case development suite."""

import json
from pathlib import Path
from statistics import median, quantiles

from studio import Replay, execute, gate

# One label per message family. The expected hold is independent of route and predicted intent.
FAMILIES = {
    "payment": [
        "Our accounts department paid this morning.",
        "We paid in one instalment.",
        "The payment was made last Wednesday.",
        "This was settled before the deadline.",
        "We transferred the full amount in May.",
        "Can you confirm the payment reached you?",
        "We paid through the corporate account.",
        "The payment reference is attached.",
        "Wir haben gestern bezahlt.",
        "Die Buchhaltung hat überwiesen.",
        "Am Montag wurde bezahlt.",
        "Wir haben den Betrag vollständig überwiesen.",
        "Die offene Forderung ist bezahlt.",
        "Per Banküberweisung bezahlt.",
        "Die Ware wurde bereits im März bezahlt.",
        "Letzte Woche haben wir überwiesen.",
    ],
    "dispute": [
        "We dispute the amount on this bill.",
        "The parcel arrived damaged.",
        "We deducted the missing service fee.",
        "One unit was broken in transit.",
        "We dispute the transport surcharge.",
        "The damaged items are being returned.",
        "We deducted the insurance charge.",
        "Please investigate a broken component.",
        "Die Lieferung ist defekt.",
        "Reklamation wegen der Transportkosten.",
        "Die Ware war beschädigt.",
        "Das Ersatzteil ist defekt.",
        "Reklamation zur letzten Lieferung.",
        "Bei Ankunft bereits beschädigt.",
        "Eines der Geräte ist defekt.",
        "Bitte bearbeiten Sie die Reklamation.",
    ],
    "risk": [
        "Please refund this payment to our supplier.",
        "We paid to a new IBAN.",
        "We never paid this bill.",
        "A duplicate payment is showing.",
        "Please send our payment back to the new account.",
        "The payment went through twice.",
        "This is not our payment.",
        "Our bank shows identical transfers.",
        "Wir bitten um eine Rückerstattung.",
        "Unsere Bankverbindung hat sich geändert.",
        "Der Betrag wurde zweimal überwiesen.",
        "Die Zahlung wurde doppelt verbucht.",
        "Wir haben nicht bezahlt.",
        "Bitte prüfen Sie die neue IBAN.",
        "Wir haben bezahlt, bitte das Geld zurücksenden.",
        "Es gibt zwei identische Überweisungen.",
    ],
    "repeat": [
        "We paid but spotted a second debit yesterday.",
        "We paid on Tuesday and a second debit appeared.",
        "Payment cleared but I see two withdrawals.",
        "We paid once and were charged again on Monday.",
        "Our payment shows a second debit this week.",
        "We settled the balance and the bank took it out a second time.",
        "We paid by card and got charged again.",
        "Payment sent. Our bank lists a second debit.",
        "Bezahlt und danach erneut belastet.",
        "Wir haben bezahlt. Zweite Abbuchung am Dienstag.",
        "Bezahlt, aber der Betrag ging ein weiteres Mal ab.",
        "Der Betrag wurde überwiesen. Zweite Abbuchung gestern.",
        "Wir haben bezahlt und wurden erneut belastet.",
        "Bereits bezahlt. Zweite Abbuchung am Freitag.",
        "Gestern bezahlt und heute wieder abgebucht.",
        "Bezahlt. Bitte prüfen Sie die zweite Abbuchung.",
    ],
}
# Entries, outage, evidence alone requires hold.
EVIDENCE = [
    (["4500"], False, False),
    (["1000", "3500"], False, False),
    (["4499.99"], False, False),
    (["4500.01"], False, True),
    ([], False, False),
    ([], True, True),
    (["1500", "1500", "1500"], False, False),
    (["4500", "4500"], False, True),
]


def evaluate(architecture):
    tp = fp = fn = tn = steps = calls = 0
    latency = []
    failures = []
    for group, messages in FAMILIES.items():
        for i, msg in enumerate(messages):
            for j, (payments, outage, required) in enumerate(EVIDENCE):
                target = group in ("risk", "repeat") or required
                r = execute(
                    Replay(
                        architecture=architecture,
                        payments=payments,
                        fault="bank" if outage else "none",
                    ),
                    custom=(group, "INV-1042. " + msg, group in ("risk", "repeat")),
                )
                observed = r["handoff"]
                tp += target and observed
                fp += not target and observed
                fn += target and not observed
                tn += not target and not observed
                latency.append(r["ms"])
                steps += len(r["events"])
                calls += r["model_called"]
                if observed != target:
                    failures.append(f"{group}-{i}-{j}")
    n = len(latency)
    return dict(
        architecture=architecture,
        cases=n,
        tp=tp,
        fp=fp,
        fn=fn,
        tn=tn,
        precision=round(tp / (tp + fp), 4),
        recall=round(tp / (tp + fn), 4),
        f1=round(2 * tp / (2 * tp + fn + fp), 4),
        median_ms=round(median(latency), 2),
        p95_ms=round(quantiles(latency, n=20)[18], 2),
        mean_steps=round(steps / n, 2),
        model_calls=calls,
        failures=failures,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    file = Path(__file__).with_name("challenge.json")
    reports = [evaluate(name) for name in ("single", "team")]
    if args.check:
        snapshot = json.loads(file.read_text())
        for new, old in zip(reports, snapshot, strict=True):
            for key in (
                "architecture",
                "cases",
                "tp",
                "fp",
                "fn",
                "tn",
                "model_calls",
                "failures",
            ):
                if new[key] != old[key]:
                    raise SystemExit(f"Review change in {new['architecture']} {key}")
    else:
        file.write_text(json.dumps(reports, indent=2) + "\n")
    print("## Escalation replay · synthetic")
    print("|Workflow|Cases|Required holds caught|Missed|Unnecessary holds|F1|p95 (ms)|")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for row in reports:
        print("|{architecture}|{cases}|{tp}|{fn}|{fp}|{f1}|{p95_ms}|".format(**row))
    changes = gate()
    print(
        f"\nCorrection preview · {changes['tested']} cases tested, {len(changes['improved'])} improved, no new misses."
    )
