import json
import unittest
from unittest.mock import patch

from starlette.testclient import TestClient

import playground
import studio
from evaluations.challenge import EVIDENCE, FAMILIES


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(playground.web, base_url="http://127.0.0.1:8790")
        self.addCleanup(self.client.close)

    def post(self, **body):
        return self.client.post("/studio/run", json=body)

    def test_scoped_review(self):
        self.assertEqual(self.post(action="approve").status_code, 400)
        self.assertEqual(self.post(version="reviewed").status_code, 400)
        first = self.post(action="qa").json()
        self.assertFalse(first["passed"])
        self.assertEqual(len(first["checks"]), 5)
        self.assertEqual(
            self.post(action="approve", token=first["token"]).status_code, 400
        )
        preview = self.post(action="preview", token=first["token"]).json()
        self.assertEqual(preview["tested"], 30)
        version = self.post(action="approve", token=preview["token"]).json()
        self.assertEqual(
            self.post(action="approve", token=preview["token"]).status_code, 400
        )
        for case in ("debit", "similar", "normal"):
            r = self.post(case=case, version="reviewed", **version).json()
            self.assertTrue(r["passed"])
            self.assertEqual(r["handoff"], case != "normal")
            self.assertNotIn("ticket", r)
        self.assertFalse(self.post().json()["handoff"])
        with patch("playground.time.monotonic", return_value=float("inf")):
            with self.assertRaises(ValueError):
                playground.valid(version["token"], "approved")

    def test_recovery(self):
        tools = {
            "erp": "retry",
            "database": "stop",
            "duplicate": "deduplicate",
            "pdf": "quarantine",
            "worker": "resume",
            "model": "mail",
            "conflict": "pdf",
            "bank": "request",
        }
        for arch in ("single", "team"):
            for fault, tool in tools.items():
                with self.subTest(arch=arch, fault=fault):
                    r = studio.execute(
                        studio.Replay(case="normal", architecture=arch, fault=fault)
                    )
                    path = [e["tool"] for e in r["events"]]
                    self.assertIn(tool, path)
                    self.assertEqual(r["writes"], 0)
                    self.assertEqual(
                        r["handoff"],
                        fault in ("database", "pdf", "model", "bank", "conflict"),
                    )
                    if fault == "worker":
                        self.assertEqual(path.count("invoice"), 1)
                    if fault == "duplicate":
                        self.assertEqual(r["bank_status"], "balanced")

    def test_generated_inputs(self):
        for item, expected in [
            ({"finding": "matched", "split_cents": 270000, "delta_cents": 1}, 7),
            ({"split_cents": 0, "code": "invalid"}, 5),
        ]:
            with patch(
                "knowledge.ollama",
                return_value=dict(
                    response=json.dumps(item), eval_count=4, prompt_eval_count=50
                ),
            ):
                r = studio.qa(studio.Replay(), ai=True)
                self.assertEqual(len(r["checks"]), expected)
                self.assertFalse(r["passed"])
                if expected == 7:
                    self.assertIn("discarded", r["hypothesis"])
                    self.assertEqual(r["checks"][-1]["payments"], ["4500.01"])

    def test_contract(self):
        for payload in (
            {"case": "unknown"},
            {"payments": ["-1"]},
            {"payments": ["NaN"]},
            {"fault": "exec"},
            {"correction": "arbitrary"},
        ):
            self.assertEqual(self.post(**payload).status_code, 400)
        self.assertEqual(len(set(sum(FAMILIES.values(), []))) * len(EVIDENCE), 512)
        self.assertTrue(self.post(architecture="team").json()["passed"])
        self.assertEqual(self.client.get("/studio/config").status_code, 200)

    def test_scoped_model_comparison(self):
        with patch.object(playground, "LOCAL", False):
            self.assertEqual(self.post(compare="llama", local=True).status_code, 400)
        with (
            patch.object(playground, "LOCAL", True),
            patch.object(
                studio.lab, "infer", return_value=dict(intent="payment", tokens=41)
            ) as infer,
        ):
            result = self.post(case="unclear", local=True, compare="llama").json()
            self.assertEqual(infer.call_args.args[1], "llama3.2:latest")
            self.assertEqual(result["tokens"], 41)
            self.assertNotIn("ticket", result)
            self.assertEqual(self.post(compare="custom", local=True).status_code, 400)
