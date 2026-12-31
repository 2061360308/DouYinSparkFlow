import os
from pathlib import Path
import subprocess
import sys
import unittest
import tempfile
from scripts.release_tag import resolve


class ReleaseTagTests(unittest.TestCase):
    def test_push_uses_tag_ref(self):
        meta = resolve("push", "tag", "release-v3.3.1", "9.9.9", "3.0.0", [])
        self.assertEqual(meta["tag"], "release-v3.3.1")
        self.assertEqual(meta["should_build"], "true")

    def test_manual_input_and_version_fallback(self):
        for raw, expected in [("release-v3.3.2", "3.3.2"), ("3.3.2", "3.3.2"), ("", "3.3.1")]:
            meta = resolve("workflow_dispatch", "branch", "main", raw, "3.3.1\n", [])
            self.assertEqual(meta["tag"], "release-v" + expected)
            self.assertEqual(meta["version"], expected)

    def test_main_builds_only_new_versions(self):
        for version, build in [("3.3.1", "false"), ("3.3.2", "false"), ("3.3.10", "true")]:
            meta = resolve("push", "branch", "main", "", version, ["release-v3.3.2"])
            self.assertEqual(meta["should_build"], build)
            self.assertEqual(meta["create"], build)

    def test_noncanonical_tags_rejected(self):
        for tag in ["3.0.1", "v3.3.1", "release-v3.4.0-rc.1+build.2"]:
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                resolve("push", "tag", tag, "", "", [])

    def test_shell_and_output_syntax_is_rejected_as_data(self):
        for tag in ['v1.0;$(echo test)', 'v1.0";echo test;"', 'v1`echo test`',
                    'v1\ntag=other', 'v1\rtest', '-v1', '', 'v1..2', 'v1.lock', 'v1.']:
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                resolve("push", "tag", tag, "", "3.3.1", [])

    def test_invalid_manual_input_cannot_fall_back_to_version(self):
        with self.assertRaises(ValueError):
            resolve("workflow_dispatch", "branch", "main", "release-v1\nextra=true", "3.3.1", [])

    def test_cli_emits_only_expected_metadata(self):
        script = Path(__file__).resolve().parents[1] / "scripts/release_tag.py"
        with tempfile.TemporaryDirectory() as cwd:
            Path(cwd, "VERSION").write_text("3.3.1", encoding="utf8")
            for tag, code in [("3.3.1", 0), ("release-v1\nother=true", 1)]:
                result = subprocess.run(
                    [sys.executable, str(script)], cwd=cwd,
                    env={**os.environ, "GITHUB_EVENT_NAME": "workflow_dispatch",
                         "INPUT_VERSION": tag, "PYTHONIOENCODING": "utf-8"},
                    capture_output=True, text=True, encoding="utf-8",
                )
                self.assertEqual(result.returncode, code)
                self.assertEqual(result.stdout.splitlines(), [] if code else [
                    "tag=release-v3.3.1", "version=3.3.1", "should_build=true",
                    "create=true", "is_latest=true",
                ])
