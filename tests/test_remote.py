import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar
from unittest.mock import patch

import remote


class ClientTests(unittest.TestCase):
    actor: ClassVar[dict] = {
        "id": "b3f48eae-f738-4e31-8d1e-f655f1528f89",
        "address": "docs/alex/writer",
        "principal": "jamie",
        "access": "delegate",
        "role": "Writer",
    }

    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name).resolve()
        self.enterContext(
            patch.dict(os.environ, MEDINA_CLIENT=str(self.home), MEDINA_ADDRESS="stale")
        )
        self.addCleanup(os.umask, os.umask(0o077))
        self.call = self.enterContext(patch.object(remote, "call", return_value=self.actor))

    def run_client(self, *flags, tty=False, stdin=""):
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["remote.py", *flags]),
            patch.object(sys, "stdin", io.StringIO(stdin)),
            patch.object(output, "isatty", return_value=tty),
            redirect_stdout(output),
        ):
            remote.main()
        return output.getvalue()

    def test_machine_output_and_agent_selection(self):
        address = self.actor["address"]
        for flags, tty in [
            (["whoami"], False),
            (["--json", "whoami"], True),
            (["whoami", "--json"], True),
        ]:
            self.assertEqual(json.loads(self.run_client(*flags, tty=tty)), self.actor)
            self.call.assert_called_with("whoami", "human-cli", {}, None)
        for command, op, args in [
            (
                ["ask", "docs/sam/scribe", "Which file?", "--key", "stable"],
                "request",
                {"to": "docs/sam/scribe", "question": "Which file?", "request_key": "stable"},
            ),
            (["accept", "thread-id"], "accept", {"id": "thread-id"}),
            (["reply", "thread-id", "v2"], "reply", {"id": "thread-id", "answer": "v2"}),
            (
                ["handoff", "thread-id", "alex", "--key", "k"],
                "handoff",
                {"id": "thread-id", "person": "alex", "request_key": "k"},
            ),
            (["delegate", "jamie"], "delegate", {"person": "jamie"}),
            (["revoke", "jamie"], "undelegate", {"person": "jamie"}),
        ]:
            self.run_client("--as", address, *command)
            self.call.assert_called_with(op, "human-cli", args, address)

    def test_lost_receipt_includes_retry_key(self):
        self.call.side_effect = OSError("timeout")
        error = io.StringIO()
        with redirect_stderr(error), self.assertRaises(OSError):
            self.run_client("ask", "docs/sam/scribe", "Which file?")
        self.assertIn("--key " + self.call.call_args.args[2]["request_key"], error.getvalue())

    def test_omp_binds_agent_and_only_exposes_mail_tools(self):
        self.call.side_effect = [self.actor, {"token": "mail_fixture"}, []]
        with patch.object(os, "chdir") as change, patch.object(os, "execvpe") as launch:
            self.run_client("--as", self.actor["address"], "open", "--", "--continue")
        self.call.assert_called_with("open_omp", address=self.actor["address"])
        change.assert_called_once_with(self.home / "workspaces" / self.actor["id"])
        _, argv, env = launch.call_args.args
        self.assertEqual(env["MEDINA_ADDRESS"], self.actor["address"])
        self.assertEqual(env["MEDINA_MAIL_TOKEN"], "mail_fixture")
        self.assertEqual(argv[-1], "--continue")
        with patch.dict(os.environ, env):
            self.run_client("tool", "inbox", "session-id", stdin="{}")
            self.call.assert_called_with("inbox", "session-id", {}, self.actor["address"])
            self.call.reset_mock()
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.run_client("tool", "delegate", "session-id", stdin="{}")
            self.call.assert_not_called()

    def test_terminal_board_and_art(self):
        art = self.run_client("art")
        self.assertTrue(art.isascii())
        self.assertLessEqual(max(map(len, art.splitlines())), 75)
        self.call.return_value = {
            "actor": self.actor,
            "requests": [
                {
                    "state": "requested",
                    "requester": "schema/jo/reviewer",
                    "reviewer": self.actor["address"],
                    "assigned_to": "jamie",
                    "id": "request-id",
                    "mail_unavailable": False,
                    "messages": [{"text": "\x1b[2Jschema update\r\nother text"}],
                }
            ],
        }
        output = self.run_client("team", tty=True)
        self.assertIn("[REQUESTED for jamie]", output)
        self.assertIn("jamie (delegate)", output)
        self.assertIn("schema update", output)
        self.assertNotIn("\x1b", output)
        self.assertNotIn("\r", output)
