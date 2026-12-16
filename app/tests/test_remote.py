import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.client import IncompleteRead
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar
from unittest.mock import call, patch

import remote


class ClientTests(unittest.TestCase):
    actor: ClassVar[dict] = {
        "id": "b3f48eae-f738-4e31-8d1e-f655f1528f89",
        "address": "docs/alex/writer",
        "principal": "jamie",
        "access": "delegate",
        "role": "Writer",
    }
    session: ClassVar[dict] = {
        "id": "shared-id",
        "title": "Naming",
        "address": actor["address"],
        "owner": "alex",
        "controller": "alex",
        "is_controller": True,
        "offered_to": None,
        "epoch": 7,
        "grants": [],
        "turns": [],
    }
    turn: ClassVar[dict] = {
        "id": "turn-id",
        "request_key": "key-one",
        "prompt": "Which name?",
        "answer": None,
        "sponsor": "alex",
        "status": "running",
        "model": None,
        "usage": None,
        "created_at": "2026-12-11 00:00:00",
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

    def test_directory_and_receiver_leave_on_interrupt(self):
        self.call.return_value = [dict(self.actor, availability="listening")]
        shown = self.run_client("directory", "--find", "alex", "--listening", tty=True)
        self.assertIn("[* LISTENING]", shown)
        self.call.assert_called_once_with(
            "directory", "human-cli", {"q": "alex", "listening": "1"}, None
        )
        self.call.reset_mock()
        with self.assertRaises(ValueError):
            self.run_client("consult", "listen")
        self.call.assert_not_called()
        lease = {"listener": "pane"}
        poll = dict(
            lease, address=self.actor["address"], availability="listening", pending=0, items=[]
        )
        self.call.side_effect = [poll, poll, {}]
        with (
            patch.object(remote, "_subscribe", return_value=None),
            patch.object(remote.asyncio, "sleep", side_effect=[None, KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.run_client("consult", "listen", tty=True)
        self.assertEqual(
            self.call.call_args_list,
            [
                call("qa_listen", args={}, address=None),
                call("qa_listen", args=lease, address=None),
                call("qa_leave", args=lease, address=None),
            ],
        )

    def test_lost_receipt_includes_retry_key(self):
        self.call.side_effect = OSError("timeout")
        error = io.StringIO()
        with redirect_stderr(error), self.assertRaises(OSError):
            self.run_client("ask", "docs/sam/scribe", "Which file?")
        self.assertIn("--key " + self.call.call_args.args[2]["request_key"], error.getvalue())

    def test_mail_bodies_can_stay_out_of_argv(self):
        text = "Two lines\n" + "é" * 3990
        self.run_client("ask", "docs/sam/scribe", "-", "--key", "same", stdin=text)
        self.call.assert_called_once_with(
            "request",
            "human-cli",
            {"to": "docs/sam/scribe", "question": text, "request_key": "same"},
            None,
        )
        self.run_client("reply", "thread-id", "-", stdin=text)
        self.call.assert_called_with(
            "reply", "human-cli", {"id": "thread-id", "answer": text}, None
        )
        self.call.reset_mock()
        for command in ("ask", "reply"):
            for invalid in (" \n", "x" * 4001):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                    self.run_client(command, "peer", "-", stdin=invalid)
                self.assertEqual(error.exception.code, 2)
        self.call.assert_not_called()

    def test_agent_cannot_remove_workstation_login_or_manage_enrollment(self):
        ticket = self.home / "login.key"
        ticket.write_text("a" * 64)
        for key in ("MEDINA_MAIL_TOKEN", "MEDINA_KNOWLEDGE_TOKEN"):
            with patch.dict(os.environ, {key: "workload"}):
                for cmd in ("logout", "login", "enroll"):
                    with self.assertRaisesRegex(ValueError, "outside an agent session"):
                        self.run_client(cmd)
            self.assertTrue(ticket.exists())
        self.call.assert_not_called()

    def test_workstation_keys_are_private_and_validated_before_sending(self):
        (self.home / "endpoint").write_text("https://station.example")
        (self.home / "client.key").write_text("a" * 64)
        (self.home / "login.key").write_text("b" * 64)
        with (
            patch("remote.ssl.create_default_context"),
            patch.dict(os.environ, MEDINA_CLIENT=str(self.home), clear=True),
        ):
            self.assertIn("X-Medina-Login", remote._connection()[2])
            for name in ("client.key", "login.key"):
                path = self.home / name
                path.chmod(0o644)
                with self.assertRaisesRegex(ValueError, "private"):
                    remote._connection()
                path.chmod(0o600)
                path.write_text("malformed-key")
                with self.assertRaises(ValueError) as error:
                    remote._connection()
                self.assertNotIn("malformed-key", str(error.exception))
                path.write_text("a" * 64)
            ticket = self.home / "login.key"
            ticket.unlink()
            ticket.symlink_to(self.home / "client.key")
            with self.assertRaises(OSError):
                remote._connection()
            self.assertNotIn("X-Medina-Login", remote._connection(include_login=False)[2])
            for key in ("MEDINA_MAIL_TOKEN", "MEDINA_KNOWLEDGE_TOKEN"):
                for value in ("", "wrong", "a" * 64):
                    with patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                        remote._connection()
            with patch.dict(os.environ, MEDINA_MAIL_TOKEN="mail_" + "a" * 64):
                self.assertNotIn("X-Medina-Login", remote._connection()[2])

    def test_shared_session_commands(self):
        self.call.return_value = self.session
        address = self.actor["address"]
        for flags in (
            ["--json", "session", "new", "Naming"],
            ["session", "--json", "new", "Naming"],
            ["session", "new", "Naming", "--json"],
        ):
            result = self.run_client("--as", address, *flags, tty=True)
            self.call.assert_called_with("session_new", "human-cli", {"title": "Naming"}, address)
            self.assertEqual(json.loads(result), self.session)
        for op, extra, person in (
            ("offer", ["jamie"], {"person": "jamie"}),
            ("take", [], {}),
            ("detach", [], {}),
            ("revoke", ["jamie"], {"person": "jamie"}),
        ):
            with self.subTest(op=op):
                self.call.reset_mock()
                result = self.run_client("session", op, "shared-id", *extra)
                self.assertEqual(json.loads(result), self.session)
                self.assertEqual(
                    self.call.call_args_list,
                    [
                        call("session_show", "human-cli", {"id": "shared-id"}, None),
                        call(
                            "session_" + op,
                            "human-cli",
                            {"id": "shared-id", "epoch": "7", **person},
                            None,
                        ),
                    ],
                )

    def test_shared_turn_waits_for_the_same_receipt(self):
        running = dict(self.session, turns=[self.turn])
        done = dict(self.turn, status="complete", answer="MedinaStation")
        later = dict(self.turn, request_key="key-two")
        result = dict(self.session, turns=[done, later])
        self.call.side_effect = [self.session, running, result]
        with patch.object(remote.time, "sleep") as sleep:
            output = self.run_client(
                "session", "send", "shared-id", "Which name?", "--key", "key-one"
            )
        self.assertEqual(json.loads(output), result)
        sleep.assert_called_once_with(1)
        show = call("session_show", "human-cli", {"id": "shared-id"}, None)
        payload = {
            "id": "shared-id",
            "prompt": "Which name?",
            "request_key": "key-one",
            "epoch": "7",
        }
        self.assertEqual(
            self.call.call_args_list, [show, call("session_send", "human-cli", payload, None), show]
        )

    def test_shared_turn_accepts_stdin_and_matches_trimmed_key(self):
        prompt = "x\n" + "é" * 3998
        done = dict(self.turn, prompt=prompt, status="complete", answer="Done")
        result = dict(self.session, turns=[done])
        self.call.side_effect = [self.session, result]
        output = self.run_client(
            "session", "send", "shared-id", "-", "--key", "  key-one\n", stdin=prompt
        )
        self.assertEqual(json.loads(output), result)
        payload = self.call.call_args.args[2]
        self.assertEqual(payload["prompt"], prompt)
        self.assertEqual(payload["request_key"], "key-one")

    def test_shared_turn_rejects_oversized_stdin_or_blank_key_before_dispatch(self):
        for prompt, key in (("x" * 4001, "key-one"), ("ok", "   ")):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                self.run_client("session", "send", "shared-id", "-", "--key", key, stdin=prompt)
            self.assertEqual(error.exception.code, 2)
            self.call.assert_not_called()

    def test_lost_turn_receipt_preserves_generated_key(self):
        self.call.side_effect = [self.session, IncompleteRead(b"{")]
        error = io.StringIO()
        with redirect_stderr(error), self.assertRaises(IncompleteRead):
            self.run_client("session", "send", "shared-id", "Which name?")
        self.assertEqual(self.call.call_count, 2)
        key = self.call.call_args.args[2]["request_key"]
        self.assertRegex(key, r"^[a-f0-9]{32}$")
        self.assertIn("--key " + key, error.getvalue())
        self.assertIn("session show shared-id", error.getvalue())

    def test_unresolved_turn_does_not_resubmit(self):
        for status in ("running", "uncertain"):
            with self.subTest(status=status):
                self.call.reset_mock()
                self.call.side_effect = [
                    self.session,
                    dict(self.session, turns=[dict(self.turn, status=status)]),
                ]
                error = io.StringIO()
                with (
                    patch.object(remote.time, "monotonic", side_effect=[0, 181]),
                    redirect_stderr(error),
                    self.assertRaises(SystemExit) as outcome,
                ):
                    self.run_client(
                        "session", "send", "shared-id", "Which name?", "--key", "key-one"
                    )
                self.assertEqual(outcome.exception.code, 1)
                self.assertEqual(self.call.call_count, 2)
                self.assertIn(status, error.getvalue())
                self.assertIn("Do not resubmit", error.getvalue())
                self.assertIn("key-one", error.getvalue())

    def test_interrupt_stops_waiting_and_preserves_key(self):
        self.call.side_effect = [self.session, dict(self.session, turns=[self.turn])]
        error = io.StringIO()
        with (
            patch.object(remote.time, "sleep", side_effect=KeyboardInterrupt),
            redirect_stderr(error),
            self.assertRaises(SystemExit) as outcome,
        ):
            self.run_client(
                "session", "send", "shared-id", "Which name?", "--key", "key-one", tty=True
            )
        self.assertEqual(outcome.exception.code, 130)
        self.assertEqual(self.call.call_count, 2)
        self.assertIn("leaves the turn running", error.getvalue())
        self.assertIn("--key key-one", error.getvalue())

    def test_shared_session_display_and_watch(self):
        summary = {k: v for k, v in self.session.items() if k != "turns"}
        self.call.return_value = [summary]
        self.assertIn("[IN CONTROL]", self.run_client("session", "list", tty=True))
        self.call.assert_called_once_with("session_list", "human-cli", {}, None)
        turn = dict(
            self.turn,
            status="complete",
            answer="Medina\x1b[2J\r\nStation",
            model="fixture",
            usage={"input": 3},
        )
        self.call.return_value = dict(
            self.session,
            offered_to="jamie",
            grants=[{"person": "jamie", "expires_at": "2026-12-12 00:00:00"}],
            turns=[turn],
        )
        output = self.run_client("session", "offer", "shared-id", "jamie", tty=True)
        for text in (
            "all past and future text",
            "24 hours",
            "Offered to jamie",
            "Sponsor alex",
            "Which name?",
            "Medina",
            "Station",
            "fixture",
            '"input": 3',
        ):
            self.assertIn(text, output)
        self.assertNotIn("\x1b", output)
        self.assertNotIn("\r", output)
        self.call.reset_mock()
        with (
            patch.object(remote.time, "sleep", side_effect=KeyboardInterrupt) as sleep,
            self.assertRaises(KeyboardInterrupt),
        ):
            self.run_client("session", "show", "shared-id", "--watch", tty=True)
        sleep.assert_called_once_with(5)
        self.call.assert_called_once_with("session_show", "human-cli", {"id": "shared-id"}, None)
        self.call.reset_mock()
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_client("session", "show", "shared-id", "--watch", "--json", tty=True)
        self.call.assert_not_called()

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
            for op in ("delegate", "session_send", "session_take", "session_show"):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    self.run_client("tool", op, "session-id", stdin="{}")
            self.call.assert_not_called()

    def test_station_art_fits_the_pane_and_redirects_to_full_size(self):
        full = remote.ART.read_text(encoding="ascii")
        compact = remote.ART.with_name("medina-compact.txt").read_text(encoding="ascii")
        self.assertNotEqual(full, compact)
        for width, expected in ((73, full), (72, compact), (32, compact), (31, "MedinaStation\n")):
            with (
                self.subTest(width=width),
                patch(
                    "remote.shutil.get_terminal_size", return_value=os.terminal_size((width, 24))
                ),
            ):
                self.assertEqual(self.run_client("art", tty=True), expected)
                self.assertLessEqual(max(map(len, expected.splitlines())), width)
                self.assertEqual(self.run_client("art"), full)
        with patch.object(remote, "ART", self.home / "missing.txt"):
            self.assertEqual(self.run_client("art"), "MedinaStation\n")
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
