import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet, InvalidToken
import backup
import evaluate_agent
import feed
import odoo


class ManagedTests(unittest.TestCase):
    def test_scoped_feed(self):
        row = dict(
            key="10",
            company="1",
            ref="INV",
            client="Example",
            amount=90,
            currency="USD",
            due="2026-01-01",
            reply="",
            credits=[],
        )
        data = dict(company="1", created=time.time(), rows=[row])
        self.assertEqual(feed.validate(data, "1"), [row])
        for bad in [
            dict(data, created=time.time() - 151),
            dict(data, company="2"),
            dict(data, rows=[dict(row, company="2")]),
            dict(data, rows=[dict(row, email="test")]),
            dict(data, rows=[row, row]),
        ]:
            with self.assertRaises(ValueError):
                feed.validate(bad, "1")

    def test_no_docker_fallback(self):
        with (
            tempfile.TemporaryDirectory() as name,
            patch.object(odoo, "DIRECTORY", Path(name)),
            patch("feed.load", side_effect=ValueError),
            patch("odoo.development_snapshot") as direct,
        ):
            (Path(name) / "oidc.json").touch()
            with self.assertRaises(ValueError):
                odoo.snapshot()
            direct.assert_not_called()

    def test_backup(self):
        with (
            tempfile.TemporaryDirectory() as name,
            patch.object(backup, "DIRECTORY", Path(name)),
            patch("backup.command", return_value=b"PGDMP-example") as cmd,
        ):
            key = Path(name) / "test.key"
            key.touch(mode=0o600)
            key.write_bytes(Fernet.generate_key())
            archive = backup.create(key)
            self.assertEqual(
                backup.cipher(key).decrypt(archive.read_bytes()), b"PGDMP-example"
            )
            archive.write_bytes(archive.read_bytes()[:20])
            with self.assertRaises(InvalidToken):
                backup.drill(key, archive)
            self.assertEqual(cmd.call_count, 1)

    def test_private_examples(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "data.jsonl"
            path.write_text(
                json.dumps(dict(reply="Private message", credits=[], expected="Review"))
            )
            cases = evaluate_agent.business_cases(path)
            with patch("app.investigate", side_effect=lambda row: self.fake(row)):
                report = evaluate_agent.evaluate(cases)
            self.assertNotIn("Private message", json.dumps(report))

    def fake(self, row):
        row["runs"] = [dict(tool="human_review", ms=1)]
        return "Review", "Hold", []

    def test_managed_session(self):
        try:
            import managed
        except ModuleNotFoundError as e:
            if e.name not in ("authlib", "flask"):
                raise
            self.skipTest("Install requirements-managed.txt")
        cfg = dict(
            issuer="https://example.invalid",
            client_id="test",
            client_secret="fixture",
            roles={"user@example.invalid": "viewer"},
        )
        claims = dict(
            iss=cfg["issuer"],
            sub="test",
            email="user@example.invalid",
            email_verified=False,
            exp=time.time() + 300,
        )
        with (
            patch.object(managed, "config", return_value=cfg),
            patch.object(managed.app, "DB"),
            patch.object(managed.app, "refresh_workspace"),
            patch.object(managed, "OAuth") as oauth,
        ):
            oauth.return_value.register.return_value.authorize_access_token.return_value = {
                "userinfo": claims
            }
            client = managed.create().test_client()
            origin = managed.ORIGIN
            self.assertEqual(client.get("/cases", base_url=origin).status_code, 401)
            self.assertEqual(client.get("/callback", base_url=origin).status_code, 403)
            claims["email_verified"] = True
            self.assertEqual(client.get("/callback", base_url=origin).status_code, 302)
            self.assertEqual(client.get("/", base_url=origin).status_code, 200)
            self.assertEqual(
                client.post(
                    "/logout",
                    base_url=origin,
                    headers={"Origin": "https://example.invalid"},
                ).status_code,
                403,
            )
            self.assertEqual(
                client.post(
                    "/cases",
                    base_url=origin,
                    headers={"Origin": origin},
                    json={"action": "sync"},
                ).status_code,
                403,
            )
            cfg["roles"].clear()
            self.assertEqual(client.get("/", base_url=origin).status_code, 403)
            self.assertEqual(client.get("/cases", base_url=origin).status_code, 401)
