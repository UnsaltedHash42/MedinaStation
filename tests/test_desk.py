"""The personal desk exposes only authorized metadata and actions for this device."""

import io
import json
import os
import secrets
import sys
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from starlette.testclient import TestClient
from test_accounts import NamedProfiles
from test_sessions import Model

import remote
from access import disable
from desk import overview
from hosted import app, grant


class DeskTests(NamedProfiles):
    def items(self, device: str, **kwargs) -> list:
        return self.call(device, "desk", **kwargs)["items"]

    def test_mail_by_device_and_visible_project(self):
        rid = self.send()
        self.station.register("edit/sam/editor", "Editor")
        self.enroll("laptop", "sam")
        self.assertEqual(self.items("lee"), [])
        self.assertEqual(self.items("sam", project="docs"), [])
        self.assertEqual(self.items("alex", project="schema"), [])
        (outgoing,) = self.items("alex", project="docs")
        self.assertEqual((outgoing["kind"], outgoing["peer"]), ("sent", self.reviewer))
        self.assertEqual(self.items("alex", actionable="1"), [])
        (incoming,) = self.items("sam", project="schema", actionable="1")
        self.assertEqual((incoming["id"], incoming["action"]), (rid, "accept"))
        self.call("sam", "accept", id=rid, address=self.reviewer, session="human-cli")
        self.assertEqual(self.items("sam", actionable="1")[0]["action"], "reply")
        self.assertEqual(self.items("laptop", actionable="1"), [])
        self.call(
            "sam",
            "reply",
            id=rid,
            address=self.reviewer,
            session="human-cli",
            answer="Private answer",
        )
        self.assertEqual(self.items("sam", actionable="1"), [])
        for device in ("sam", "alex"):
            (done,) = self.items(device)
            self.assertEqual((done["state"], done["holder"]), ("answered", "sam"))
            self.assertNotIn("Private answer", json.dumps(done))
            self.assertNotIn("Which revision?", json.dumps(done))
            self.assertNotIn("session", json.dumps(done))

    def test_delegated_handoff_and_expiry(self):
        rid = self.send()
        grant_info = self.call("sam", "delegate", person="lee")
        self.call("sam", "accept", id=rid)
        self.call("sam", "handoff", id=rid, person="lee", request_key="move")
        self.assertEqual(self.items("sam", actionable="1"), [])
        (row,) = self.items("lee", actionable="1")
        self.assertEqual((row["id"], row["access"], row["holder"]), (rid, "delegate", "lee"))
        self.assertEqual(row["expires_at"], grant_info["expires_at"])
        self.call("sam", "undelegate", person="lee")
        self.assertEqual(self.items("lee"), [])
        self.call("sam", "delegate", person="lee")
        self.station.db.execute("UPDATE delegates SET expires_at=CURRENT_TIMESTAMP")
        self.assertEqual(self.items("lee"), [])
        self.call("sam", "delegate", person="lee")
        disable(self.station, "sam")
        self.assertEqual(self.items("lee"), [])

    def test_no_double_count_or_relay_reads(self):
        rid = self.send()
        self.call("sam", "delegate", person="alex")
        with patch("station.Workspace", side_effect=AssertionError("Opened Relay")):
            (row,) = self.items("alex")
            self.assertEqual((row["id"], row["kind"]), (rid, "inbox"))
            (out,) = self.items("alex", project="docs")
            self.assertEqual((out["kind"], out["address"]), ("sent", self.writer))

    def test_only_personal_invitations_and_idle_handoffs(self):
        self.client = self.enterContext(TestClient(app(self.root, Model())))
        sid = self.call("alex", "session_new", title="Private subject")["id"]
        self.call("alex", "delegate", person="lee")
        self.assertEqual(self.items("lee"), [])
        offer = self.call("alex", "session_offer", id=sid, person="sam", epoch="1")
        (invite,) = self.items("sam", actionable="1", project="docs")
        self.assertEqual(
            (invite["state"], invite["action"], invite["access"]), ("invited", "take", "guest")
        )
        self.assertEqual(invite["expires_at"], offer["grants"][0]["expires_at"])
        self.assertNotIn("Private subject", json.dumps(invite))
        self.assertEqual(self.items("alex", actionable="1"), [])
        self.station.db.execute(
            """INSERT INTO shared_turns(id,session_id,request_key,sponsor,prompt,status)
               VALUES ('t',?,'private-retry-key','alex','private input','running')""",
            (sid,),
        )
        self.assertEqual(self.items("sam", actionable="1"), [])
        self.assertEqual(self.items("sam")[0]["state"], "running")
        self.station.db.execute("UPDATE shared_turns SET status='uncertain'")
        self.assertEqual(self.items("sam", actionable="1"), [])
        self.station.db.execute(
            "UPDATE shared_turns SET status='complete', answer='private output'"
        )
        self.call("sam", "session_take", id=sid, epoch=str(offer["epoch"]))
        (row,) = self.items("sam")
        self.assertEqual(row["state"], "in control")
        self.assertNotIn("private", json.dumps(row))
        self.enroll("tablet", "sam")
        self.assertEqual(self.items("tablet")[0]["state"], "view only")
        self.station.db.execute("UPDATE shared_sessions SET expires_at=CURRENT_TIMESTAMP")
        self.assertEqual(self.items("sam"), [])
        (owner,) = self.items("alex")
        self.assertIsNone(owner["peer"])
        self.assertIsNone(owner["expires_at"])
        self.assertEqual(owner["state"], "detached")

    def test_page_boundaries_filters_and_auth(self):
        for key in range(3):
            self.call("alex", "request", to=self.reviewer, request_key=str(key), question="Sample")
        page = self.call("sam", "desk", limit="2")
        self.assertEqual(page["next_offset"], 2)
        rest = self.call("sam", "desk", limit="2", offset="2")
        self.assertIsNone(rest["next_offset"])
        self.assertEqual(page["items"] + rest["items"], self.items("sam"))
        with patch.object(
            remote.shutil, "get_terminal_size", return_value=os.terminal_size((80, 6))
        ):
            rendered = remote.render("desk", page, watch=True)
            self.assertIn("--offset 1", rendered)
            self.assertNotIn(page["items"][1]["id"], rendered)
        for args in (
            {"offset": "-1"},
            {"limit": "101"},
            {"limit": "0"},
            {"project": "../"},
            {"actionable": "yes"},
            {"person": "alex"},
        ):
            self.call("sam", "desk", **args, expected=400)
        self.client_keys["omp"] = self.call("sam", "open_omp")["token"]
        self.client_keys["old"] = secrets.token_hex(32)
        grant(self.root, self.writer, self.digest("old"))
        for device in ("omp", "old"):
            self.call(device, "desk", expected=403)
        with self.assertRaises(PermissionError):
            overview(self.station, "sam", "unknown-device", {})

    def test_cli_watch_and_json(self):
        self.send()
        page = self.call("sam", "desk", project="schema", actionable="1", limit="5")
        page["items"][0]["peer"] += "\x1b[H"
        flags = ["remote.py", "desk", "--project", "schema", "--actionable", "--limit", "5"]
        self.addCleanup(os.umask, os.umask(0o077))
        with patch.object(remote, "call", return_value=page) as send:
            output = io.StringIO()
            with patch.object(sys, "argv", [*flags, "--json"]), redirect_stdout(output):
                remote.main()
            self.assertEqual(json.loads(output.getvalue()), page)
            send.assert_called_once_with(
                "desk", "human-cli", {"project": "schema", "actionable": "1", "limit": "5"}, None
            )
            view = io.StringIO()
            with (
                patch.object(sys, "argv", [*flags, "--watch"]),
                patch.object(view, "isatty", return_value=True),
                patch.object(remote.time, "sleep", side_effect=KeyboardInterrupt),
                redirect_stdout(view),
                self.assertRaises(KeyboardInterrupt),
            ):
                remote.main()
            self.assertIn("> ACCEPT", view.getvalue())
            self.assertNotIn("\x1b[H", view.getvalue().split("MedinaStation")[-1])
            with (
                patch.object(sys, "argv", ["remote.py", "--as", self.reviewer, "desk"]),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                remote.main()
