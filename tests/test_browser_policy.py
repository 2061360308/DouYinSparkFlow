import json
import unittest
from pathlib import Path


class BrowserPolicyTest(unittest.TestCase):
    def test_container_blocks_only_bitbrowser(self):
        root = Path(__file__).resolve().parents[1]
        policy = "docker/chromium-policy.json"
        self.assertEqual(json.loads((root / policy).read_text(encoding="utf-8")),
                         {"URLBlocklist": ["bitbrowser://*"]})
        runtime = (root / "Dockerfile").read_text(encoding="utf-8").rsplit("\nFROM ", 1)[1]
        self.assertIn(f"COPY {policy} /etc/chromium/policies/managed/spark-flow.json", runtime)
