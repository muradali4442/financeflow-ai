import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pilot


class PilotChecks(unittest.TestCase):
    def test_requirements(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            users = root / "users.json"
            users.write_text(
                json.dumps({"a": {"role": "analyst"}, "b": {"role": "reviewer"}})
            )
            users.chmod(0o600)
            cfg = root / "postgres.json"
            cfg.touch(mode=0o600)
            with self.assertRaises(ValueError):
                pilot.check_profile(root)
            (root / "postgres.active").touch()
            pilot.check_profile(root)
            cfg.chmod(0o644)
            with self.assertRaises(ValueError):
                pilot.check_profile(root)
            cfg.chmod(0o600)
            users.write_text('{"a":{"role":"analyst"}}')
            with self.assertRaises(ValueError):
                pilot.check_profile(root)

    @patch("pilot.storage.pg")
    @patch("pilot.jobs.metrics")
    def test_stale(self, metrics, pg):
        metrics.return_value = {
            "checked": "2020-01-01T00:00:00+00:00",
            "online": True,
            "failed": False,
        }
        self.assertFalse(pilot.status()["healthy"])
