"""Readiness is opt-in per agent. Only successful private polls renew it."""

import secrets
from contextlib import closing
from unittest.mock import patch

from test_accounts import NamedProfiles

from access import disable, revoke
from hosted import grant
from station import Station


class ReceiverTests(NamedProfiles):
    def setUp(self):
        super().setUp()
        proposal = self.call(
            "sam", "kb_propose", title="Hours", body="Under review", source="Handbook", base="0"
        )
        self.ref = {"id": proposal["id"], "revision": "1"}
        self.call("sam", "kb_publish", **self.ref)
        self.db = self.station.db

    def propose(self, key):
        return self.call(
            "alex", "qa_propose", question="Private marker", request_key=key, **self.ref
        )["id"]

    def test_opt_in_poll_no_bodies_or_device_data(self):
        first, second = self.propose("1"), self.propose("2")
        self.call("alex", "qa_send", id=first)
        self.assertEqual(self.call("sam", "qa_status")["availability"], "queue_only")
        self.assertEqual(self.call("alex", "directory", listening="1"), [])
        poll = self.call("sam", "qa_listen")
        self.assertEqual(poll["pending"], 1)
        self.assertEqual(poll["items"][0]["id"], first)
        self.assertNotIn(second, str(poll))
        self.assertNotIn("Private marker", str(poll))
        (agent,) = self.call("alex", "directory", q="SAM", listening="1")
        self.assertEqual(agent["address"], self.reviewer)
        self.assertEqual(agent["availability"], "listening")
        self.assertEqual(set(agent), {"id", "owner", "project", "address", "role", "availability"})
        self.assertEqual(self.call("alex", "directory", q="unmatched"), [])
        self.assertEqual(self.call("alex", "directory", q="Specialist", listening="1"), [agent])
        self.client_keys["omp"] = self.call("alex", "open_knowledge")["token"]
        for key in ("alex", "omp"):
            for result in (self.call(key, "kb_find")[0], self.call(key, "kb_read", **self.ref)):
                self.assertEqual(result["availability"], "listening")
                self.assertNotIn(poll["listener"], str(result))
        self.call("sam", "qa_decline", id=first)
        self.assertEqual(self.call("sam", "qa_listen", listener=poll["listener"])["items"], [])
        self.call("sam", "qa_leave", listener=poll["listener"])
        self.assertEqual(self.call("alex", "directory", listening="1"), [])
        self.assertNotIn(
            poll["listener"], str(list(map(tuple, self.db.execute("SELECT * FROM events"))))
        )

    def test_expiry_and_revocation_are_per_receiver(self):
        self.enroll("other", "sam")
        first = self.call("sam", "qa_listen")["listener"]
        second = self.call("other", "qa_listen")["listener"]
        self.call("other", "qa_listen", listener=first, expected=403)
        self.call("sam", "qa_leave", listener=second)
        self.db.execute("UPDATE question_listeners SET expires=unixepoch() WHERE id=?", (first,))
        self.call("sam", "qa_listen", listener=first, expected=403)
        self.assertEqual(self.call("sam", "qa_status")["availability"], "listening")
        revoke(self.station, self.digest("other"))
        self.assertEqual(self.call("sam", "qa_status")["availability"], "queue_only")
        self.call("sam", "qa_listen")
        self.db.execute("UPDATE question_listeners SET expires=unixepoch()")
        self.assertEqual(self.call("alex", "kb_find")[0]["availability"], "queue_only")

    def test_pause_stops_polling_and_only_blocks_new_deliveries(self):
        self.call("sam", "copy_enable", **self.ref)
        first, second = self.propose("1"), self.propose("2")
        self.call("alex", "qa_send", id=first)
        listener = self.call("sam", "qa_listen")["listener"]
        self.call("sam", "qa_pause")
        self.assertEqual(self.call("sam", "qa_listen")["availability"], "paused")
        self.assertEqual(self.call("alex", "kb_find")[0]["availability"], "paused")
        self.call("alex", "qa_send", id=first)
        self.call("alex", "qa_send", id=second, expected=403)
        self.call("sam", "qa_show", id=second, expected=403)
        self.assertEqual(self.call("alex", "qa_show", id=second)["state"], "proposed")
        self.call("sam", "qa_answer", id=first, answer="Confirmed")
        self.assertEqual(
            self.call("alex", "copy_ask", question="review", **self.ref)["model_turns"], 0
        )
        self.call("sam", "qa_resume")
        self.call("sam", "qa_listen", listener=listener, expected=403)
        self.assertEqual(self.call("alex", "qa_send", id=second)["state"], "queued")
        self.assertEqual(self.call("sam", "qa_status")["availability"], "queue_only")

    def test_owner_scope_and_multiple_agents(self):
        other = "docs/sam/another"
        self.call("sam", "delegate", person="lee")
        self.client_keys["mail"] = self.call("sam", "open_omp")["token"]
        self.client_keys["kb"] = self.call("sam", "open_knowledge")["token"]
        self.station.register(other, "Another")
        for op in ("qa_listen", "qa_pause", "qa_resume", "qa_leave", "qa_status"):
            for user in ("lee", "mail", "kb"):
                self.call(user, op, address=self.reviewer, expected=403)
        self.call("sam", "qa_listen", address=self.reviewer)
        self.assertEqual(self.call("sam", "qa_status", address=other)["availability"], "queue_only")
        self.assertNotIn("availability", str(self.call("mail", "directory")))
        self.call("mail", "directory", listening="1", expected=403)
        self.call("alex", "directory", listening="yes", expected=400)
        self.call("alex", "qa_listen", person="other", expected=400)

    def test_offboarding_hides_directory_and_prevents_new_mail(self):
        receipt = self.send()
        self.station.register("docs/new/agent", "Pending")
        self.assertEqual(self.call("alex", "directory", q="docs/new"), [])
        self.client_keys["old"] = secrets.token_hex(32)
        grant(self.root, "docs/new/agent", self.digest("old"))
        self.assertEqual(len(self.call("alex", "directory", q="docs/new")), 1)
        disable(self.station, "sam")
        self.assertEqual(self.call("alex", "directory", q="sam"), [])
        self.assertEqual(self.send(), receipt)
        self.call(
            "alex", "request", to=self.reviewer, question="New", request_key="new", expected=403
        )
        self.assertEqual(self.db.execute("SELECT count(*) FROM requests").fetchone()[0], 1)

    def test_mail_recipient_checked_inside_the_write_transaction(self):
        original = Station.request

        def offboard_and_send(station, *args):
            admin = Station(self.root, initialize=False)
            with closing(admin.db):
                disable(admin, "sam")
            return original(station, *args)

        with patch.object(Station, "request", offboard_and_send):
            self.call(
                "alex", "request", to=self.reviewer, question="New", request_key="new", expected=403
            )
        self.assertEqual(self.db.execute("SELECT count(*) FROM requests").fetchone()[0], 0)

    def test_upgrade_v5_preserves_queued_question(self):
        receipt = self.propose("original")
        self.call("alex", "qa_send", id=receipt)
        self.db.executescript(
            "DROP TABLE question_listeners; DROP TABLE question_pauses; PRAGMA user_version=5;"
        )
        self.station.upgrade()
        self.assertEqual(self.call("sam", "qa_listen")["items"][0]["id"], receipt)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
