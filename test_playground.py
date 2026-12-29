import json
import unittest
from unittest.mock import patch
from starlette.testclient import TestClient
import benchmark
import investigation as lab
import playground


class PlaygroundTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(playground.web, base_url="http://127.0.0.1:8790")
        self.addCleanup(self.client.close)

    def test_examples(self):
        for name, values, outage, expected, required in benchmark.CASES:
            with self.subTest(case=name, values=values):
                events = list(lab.run(lab.inputs(name, values, outage)))
                self.assertEqual(events[-1]["result"], expected)
                self.assertEqual(events[-2]["tool"], "review")
                self.assertIn(required, [e["tool"] for e in events])
                self.assertLessEqual(len(events), 20)

    def test_same_message_changes_route(self):
        single = list(lab.run(lab.inputs("split", [4500])))
        multiple = list(lab.run(lab.inputs("split", [1000, 3500])))
        self.assertNotIn("combine", [e["tool"] for e in single])
        self.assertIn("combine", [e["tool"] for e in multiple])
        self.assertTrue(any(e.get("replan") for e in multiple))

    def test_outage_and_missing_are_distinct(self):
        failure = list(lab.run(lab.inputs("receipt", outage=True)))
        self.assertTrue(failure[-1]["unavailable"])
        self.assertEqual(failure[-1]["result"], "Retry")
        self.assertIn("TX881", failure[-1]["proposal"])

    def test_no_model(self):
        with patch("investigation.classify", side_effect=TimeoutError):
            last = list(lab.run(lab.inputs("split", model=True)))[-1]
            self.assertEqual(last["result"], "Manual")

    def test_wrong_intent(self):
        with patch("investigation.classify", return_value="payment"):
            events = list(lab.run(lab.inputs("deduction", model=True)))
            self.assertEqual(events[-1]["result"], "Dispute")
            self.assertEqual(events[-1]["difference"], "350.00")

    def test_input_boundaries(self):
        for value in ([-1], [0], ["1.003"], ["NaN"], [True], [2] * 9, "123"):
            self.assertEqual(
                self.client.post(
                    "/run", json={"case": "split", "payments": value}
                ).status_code,
                400,
            )
        self.assertEqual(
            self.client.post("/run", json={"case": "unknown"}).status_code, 400
        )
        self.assertEqual(self.client.get("/cases").status_code, 404)
        self.assertEqual(
            self.client.get("/", headers={"Origin": "https://example.org"}).status_code,
            403,
        )

    def test_single_use_decision(self):
        res = self.client.post("/run", json={"case": "bundle"})
        self.assertTrue(res.headers["content-type"].startswith("application/x-ndjson"))
        events = [json.loads(line) for line in res.text.splitlines()]
        self.assertEqual(events[-1]["balance"], "3000")
        data = {"ticket": events[-1]["ticket"], "choice": "approve"}
        self.assertEqual(
            self.client.post("/decision", json=data).json(),
            dict(result="Bundle", decision="approve", external_writes=0),
        )
        self.assertEqual(self.client.post("/decision", json=data).status_code, 400)

    def test_expiry(self):
        token = playground.issue({"result": "Split"})
        with (
            patch("playground.time.monotonic", return_value=float("inf")),
            self.assertRaises(ValueError),
        ):
            playground.decide(token, "approve")

    def test_bank_evidence_is_independent_of_review_queue(self):
        for payments, status, difference in [
            ([875], "balanced", "0.00"),
            ([874.99], "short", "0.01"),
            ([875, 0.01], "over", "-0.01"),
            ([], "no_match", "875"),
        ]:
            with self.subTest(payments=payments):
                end = list(lab.run(lab.inputs("duplicate", payments)))[-1]
                self.assertEqual(end["bank_status"], status)
                self.assertEqual(end["transfer_count"], len(payments))
                self.assertEqual(end["difference"], difference)

    def test_unavailable_evidence_is_never_zero(self):
        state = lab.inputs("split")
        state["case"] = dict(state["case"], reply="INV-1042 and INV-9999 were paid.")
        for inputs, status in [
            (state, "unverified_scope"),
            (lab.inputs("split", outage=True), "unavailable"),
        ]:
            end = list(lab.run(inputs))[-1]
            self.assertEqual(end["bank_status"], status)
            for field in ("received", "difference", "transfer_count"):
                self.assertIsNone(end[field])
            self.assertEqual(
                end["balance"], None if status == "unverified_scope" else "4500"
            )
