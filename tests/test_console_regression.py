"""Web console regression tests without starting a server or cron daemon."""
import base64
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from dotenv import dotenv_values

from app.config import env_store
from app.web import http_host


ROOT = Path(__file__).resolve().parents[1]


class ConsoleTests(unittest.TestCase):
    def test_utf8_basic_auth(self):
        handler = object.__new__(http_host.ConsoleHandler)
        with patch.object(http_host, "CONSOLE_USER", "用户"), patch.object(
            http_host, "CONSOLE_TOKEN", "密:码"
        ):
            for credentials, expected in [("用户:密:码", True), ("用户:错误", False),
                                          ("其他:密:码", False), ("用户", False)]:
                encoded = base64.b64encode(credentials.encode()).decode()
                handler.headers = {"Authorization": "Basic " + encoded}
                self.assertEqual(handler._authorized(), expected)
            handler.headers = {"Authorization": "Basic ???"}
            self.assertFalse(handler._authorized())

    def test_compose_mount_and_atomic_save(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf8")
        self.assertIn(":/app/config:rw", compose)
        self.assertIn("CONSOLE_ENV_FILE: /app/config/.env", compose)
        self.assertNotIn(":/app/.env:", compose)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / ".env"
            target.write_text("CRON_HOUR=8\nCUSTOM=keep\n", encoding="utf8")
            env_store._write_updates(target, {"CRON_HOUR": "12"})
            self.assertEqual(dict(dotenv_values(target)), {"CRON_HOUR": "12", "CUSTOM": "keep"})

    @unittest.skipUnless(shutil.which("bash"), "Bash required")
    def test_restart_after_error(self):
        script = (ROOT / "docker/entrypoint-cron.sh").read_text(encoding="utf8")
        loop = script[script.index("while true;"):script.index("done") + 4]
        # First call exits nonzero. The second marks successful recovery.
        fixture = """
set -euo pipefail
attempts=0
python() {
    attempts=$((attempts + 1))
    if [ "$attempts" = 1 ]; then return 17; fi
    echo restarted
    exit 0
}
sleep() { :; }
"""
        result = subprocess.run(["bash", "-c", fixture + loop], timeout=5,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("restarted", result.stdout)
