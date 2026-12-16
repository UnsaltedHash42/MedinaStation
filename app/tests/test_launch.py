"""Public entry points must work without configured workstations or model accounts."""

import io
import json
import os
import subprocess
import sys
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import demo
import doctor

ROOT = Path(__file__).resolve().parents[1]


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_help_and_version_do_not_install_anything(self):
        def launch(*args):
            return subprocess.run(
                [ROOT.parent / "medina", *args],
                check=True,
                text=True,
                capture_output=True,
                cwd=self.root,
                env={"HOME": str(self.root), "PATH": "/bin:/usr/bin"},
            )

        self.assertIn("./medina doctor", launch("--help").stdout)
        version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
        self.assertEqual(launch("--version").stdout.strip(), "MedinaStation " + version)
        self.assertFalse(list(self.root.iterdir()))

    def test_isolated_doctor(self):
        result = subprocess.run(
            [sys.executable, "-B", ROOT / "doctor.py", "--json"],
            check=False,
            cwd=self.root,
            env={
                "HOME": str(self.root),
                "TMPDIR": str(self.root),
                "MEDINA_CLIENT": str(self.root / "real"),
                "MEDINA_MAIL_TOKEN": "private-placeholder",
                "MEDINA_KNOWLEDGE_TOKEN": "private-placeholder",
                "PATH": "/bin:/usr/bin",
            },
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(len(report["passed"]), 4)
        self.assertNotIn(str(self.root), result.stdout)
        self.assertNotIn("private-placeholder", result.stdout + result.stderr)
        self.assertFalse(list(self.root.iterdir()))

    def test_failure_summary_omits_exception_text(self):
        output = io.StringIO()
        with (
            patch.object(doctor, "check", side_effect=OSError("private details")),
            patch.object(sys, "argv", ["doctor.py", "--json"]),
            patch.object(os, "umask"),
            redirect_stdout(output),
        ):
            self.assertEqual(doctor.main(), 1)
        report = json.loads(output.getvalue())
        self.assertFalse(report["ok"])
        self.assertEqual(report["error"], "OSError")
        self.assertNotIn("private details", output.getvalue())

    def test_second_demo_cannot_replace_live_profiles_on_another_port(self):
        with (
            patch.object(demo, "DEMO", self.root),
            patch.object(sys, "argv", ["demo.py", "--port", "0"]),
            patch.object(os, "umask"),
            patch.object(demo, "prepare") as prepare,
            (self.root / ".demo.lock").open("a") as lock,
        ):
            demo.fcntl.flock(lock, demo.fcntl.LOCK_EX)
            with self.assertRaisesRegex(RuntimeError, "already running"):
                demo.main()
            prepare.assert_not_called()
