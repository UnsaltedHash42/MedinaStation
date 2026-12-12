"""Named accounts and delegation under expiry, concurrent changes and migration."""

import hashlib
import secrets
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from starlette.testclient import TestClient

from access import disable, provision, revoke
from hosted import app, grant
from station import Station


class NamedProfiles(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.station = Station(self.root)
        self.addCleanup(self.station.db.close)
        self.client_keys = {}
        self.writer = "docs/alex/writer"
        self.reviewer = "schema/sam/reviewer"
        for address in [self.writer, self.reviewer, "test/lee/reader"]:
            owner = self.station.register(address, "Specialist")["owner"]
            self.enroll(owner, owner)
        self.client = TestClient(app(self.root))
        self.addCleanup(self.client.close)

    def enroll(self, device: str, owner: str) -> None:
        self.client_keys[device] = secrets.token_hex(32)
        provision(self.root, self.digest(device), person=owner)

    def digest(self, device: str) -> str:
        return hashlib.sha256(self.client_keys[device].encode()).hexdigest()

    def call(self, device: str, op: str, *, address=None, session="same", expected=200, **args):
        result = self.client.post(
            "/v1/call",
            headers={"Authorization": "Bearer " + self.client_keys[device]},
            json={"op": op, "address": address, "session": session, "args": args},
        )
        self.assertEqual(result.status_code, expected, result.text)
        return result.json()

    def send(self) -> str:
        return self.call(
            "alex", "request", to=self.reviewer, request_key="v1", question="Which revision?"
        )["id"]


class AccountTests(NamedProfiles):
    def test_expiry_and_reclaim(self):
        req = self.send()
        self.call("sam", "delegate", person="lee")
        self.call("sam", "accept", id=req)
        self.call("sam", "handoff", id=req, person="lee", request_key="to-lee")
        accepted = self.call("lee", "accept", address=self.reviewer, id=req)
        self.assertEqual(
            self.call("sam", "handoff", id=req, person="lee", request_key="to-lee"), accepted
        )
        self.station.db.execute("UPDATE delegates SET expires_at=datetime('now', '-1 minute')")
        self.assertEqual(self.call("sam", "delegates"), [])
        self.call("lee", "reply", address=self.reviewer, id=req, answer="late", expected=403)
        self.call("sam", "handoff", id=req, person="sam", request_key="reclaim")
        reclaimed = self.call("sam", "accept", id=req)
        self.assertEqual(
            self.call("sam", "handoff", id=req, person="sam", request_key="reclaim"), reclaimed
        )
        self.assertEqual(
            self.call("sam", "handoff", id=req, person="lee", request_key="to-lee"), reclaimed
        )
        answer = self.call("sam", "reply", id=req, answer="v3")
        self.assertEqual(answer["sponsor"], "sam")
        actions = self.station.db.execute(
            "SELECT actor,action FROM events WHERE request_id=? ORDER BY seq", (req,)
        )
        self.assertEqual(
            list(map(tuple, actions)),
            [
                ("alex", "request"),
                ("sam", "accept"),
                ("sam", "handoff"),
                ("lee", "accept"),
                ("sam", "handoff"),
                ("sam", "accept"),
                ("sam", "reply"),
            ],
        )

    def test_revoke_between_authentication_and_write(self):
        req = self.send()
        self.call("sam", "delegate", person="lee")
        original = Station.respond

        def respond(station, *args):
            admin = Station(self.root, initialize=False)
            with closing(admin.db):
                revoke(admin, self.digest("lee"))
            return original(station, *args)

        with patch.object(Station, "respond", respond):
            self.call("lee", "accept", address=self.reviewer, id=req, expected=401)
        self.assertEqual(self.call("sam", "thread", id=req)["state"], "requested")

    def test_device_boundary_and_legacy_compatibility(self):
        self.enroll("sam-second", "sam")
        req = self.send()
        approved = self.call("sam", "accept", id=req)
        self.assertNotIn("reviewer_session", approved)
        actual_session = self.station.db.execute(
            "SELECT reviewer_session FROM requests WHERE id=?", (req,)
        ).fetchone()[0]
        self.call("sam-second", "reply", id=req, answer="other device", expected=400)
        self.client_keys["old"] = secrets.token_hex(32)
        grant(self.root, self.reviewer, self.digest("old"))
        self.call("old", "delegate", person="lee", expected=403)
        self.call(
            "old",
            "reply",
            session=actual_session.split("/", 1)[1],
            id=req,
            answer="incorrect",
            expected=400,
        )
        with self.assertRaisesRegex(ValueError, "already assigned"):
            provision(self.root, self.digest("old"), person="sam")
        self.call("sam", "delegate", person="lee")
        disable(self.station, "sam")
        for device in ("sam", "sam-second", "old"):
            self.call(device, "whoami", expected=401)
        self.call("lee", "board", address=self.reviewer, expected=403)
        with self.assertRaisesRegex(ValueError, "disabled"):
            self.enroll("third", "sam")

    def test_access_checked_after_mailbox_read(self):
        req = self.send()
        self.call("sam", "delegate", person="lee")
        original = Station.reviews

        def read_then_revoke(station, *args, **kwargs):
            messages = original(station, *args, **kwargs)
            admin = Station(self.root, initialize=False)
            with closing(admin.db):
                revoke(admin, self.digest("lee"))
            return messages

        for endpoint in ("thread", "inbox", "board"):
            result = self.call("lee", endpoint, address=self.reviewer, id=req)
            self.assertNotIn("sender_session", str(result))
            self.assertNotIn("reviewer_session", str(result))
        with patch.object(Station, "reviews", read_then_revoke):
            self.call("lee", "board", address=self.reviewer, expected=401)

    def test_agent_selection_is_explicit_for_multiple_owned_agents(self):
        other = "design/sam/scribe"
        self.station.register(other, "Scribe")
        self.assertEqual(len(self.call("sam", "mine")), 2)
        self.assertEqual(len(self.call("sam", "directory", q="/sam/")), 2)
        self.call("sam", "whoami", expected=400)
        self.assertEqual(self.call("sam", "whoami", address=other)["role"], "Scribe")
        self.call("sam", "delegate", address=other, person="lee")
        self.call("lee", "board", address=self.reviewer, expected=403)
        self.assertEqual(self.call("lee", "whoami", address=other)["access"], "delegate")
        self.assertEqual(self.call("lee", "whoami")["access"], "owner")

    def test_registry_upgrade_preserves_legacy_receipts(self):
        req = self.send()
        self.call("sam", "accept", id=req)
        answer = self.call("sam", "reply", id=req, answer="archive")
        with closing(sqlite3.connect(self.root / "station.db")) as db:
            db.execute("DROP INDEX requests_recipient")
            for table in (
                "question_listeners",
                "question_pauses",
                "knowledge_turns",
                "consultations",
                "knowledge_copies",
                "knowledge_revisions",
                "knowledge_packages",
                "enrollment_invites",
                "event_hashes",
                "dispatch_limits",
                "dispatch_state",
                "login_tokens",
                "login_attempts",
                "identity_links",
                "identity_provider",
                "shared_turns",
                "shared_sessions",
                "mail_tokens",
                "handoffs",
                "delegates",
                "person_keys",
                "people",
                "events",
            ):
                db.execute(f"DROP TABLE {table}")
            for column in ("requested_by", "accepted_by", "assigned_to"):
                db.execute(f"ALTER TABLE requests DROP COLUMN {column}")
            db.execute("PRAGMA user_version=0")
            db.execute("INSERT INTO client_keys VALUES(?,?)", (self.digest("alex"), self.writer))
            db.commit()
        for _ in range(2):
            with TestClient(app(self.root)) as client:
                result = client.post(
                    "/v1/call",
                    headers={"Authorization": "Bearer " + self.client_keys["alex"]},
                    json={"op": "board"},
                ).json()
                row = result["requests"][0]
                self.assertEqual(row["messages"], answer["messages"])
                self.assertEqual(row["sponsor"], "sam")
                self.assertIsNone(row["accepted_by"])
                self.assertEqual(result["actor"]["access"], "legacy")

        disable(self.station, "alex")
        self.call("alex", "whoami", expected=401)
        with self.assertRaisesRegex(ValueError, "disabled"):
            grant(self.root, self.writer, self.digest("alex"))

    def test_workload_scopes_and_expiry(self):
        self.client_keys["omp"] = self.call("sam", "open_omp")["token"]
        self.call("omp", "inbox")
        self.call("omp", "delegate", person="lee", expected=403)
        self.call("omp", "open_omp", expected=403)
        self.call("omp", "inbox", address=self.writer, expected=403)
        self.station.db.execute("UPDATE mail_tokens SET expires_at=CURRENT_TIMESTAMP")
        self.call("omp", "inbox", expected=401)

    def test_revocation_invalidates_open_omp_session(self):
        self.call("sam", "delegate", person="lee")
        self.client_keys["omp"] = self.call("lee", "open_omp", address=self.reviewer)["token"]
        req = self.send()
        self.call("omp", "accept", id=req)
        self.call("sam", "undelegate", person="lee")
        self.call("sam", "delegate", person="lee")
        self.call("omp", "reply", id=req, answer="stale", expected=401)
        self.client_keys["second"] = self.call("lee", "open_omp", address=self.reviewer)["token"]
        self.call("second", "inbox")
        revoke(self.station, self.digest("lee"))
        self.call("second", "inbox", expected=401)

    def test_renewal_does_not_extend_an_existing_workload_token(self):
        self.call("sam", "delegate", person="lee")
        self.station.db.execute("UPDATE delegates SET expires_at=datetime('now','+10 minutes')")
        expiry = self.station.db.execute("SELECT expires_at FROM delegates").fetchone()[0]
        self.client_keys["omp"] = self.call("lee", "open_omp", address=self.reviewer)["token"]
        self.call("sam", "delegate", person="lee")
        self.assertEqual(
            self.station.db.execute("SELECT expires_at FROM mail_tokens").fetchone()[0], expiry
        )
