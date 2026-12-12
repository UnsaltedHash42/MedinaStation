import hashlib
import secrets
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from hosted_exchange import check_exchange
from starlette.testclient import TestClient

from hosted import app, grant
from station import Station


class HostedTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.addresses = ["docs/alex/writer", "schema/sam/reviewer", "docs/lee/reader"]
        self.tokens = [secrets.token_hex(32) for _ in self.addresses]
        station = Station(self.root)
        with closing(station.db):
            for address, token in zip(self.addresses, self.tokens):
                station.register(address, "Specialist")
                grant(self.root, address, hashlib.sha256(token.encode()).hexdigest())

        self.client = TestClient(app(self.root))
        self.addCleanup(self.client.close)

    def call(self, person, op, args=None, **extra):
        return self.client.post(
            "/v1/call",
            headers={"Authorization": "Bearer " + self.tokens[person]},
            json={"op": op, "session": "same-client-session-id", "args": args or {}, **extra},
        )

    def test_server_refuses_missing_registry_without_creating_it(self):
        missing_root = self.root / "missing"
        with self.assertRaises(sqlite3.OperationalError):
            app(missing_root)
        self.assertFalse(missing_root.exists())

    def test_server_refuses_incomplete_registry_without_repairing_it(self):
        with closing(sqlite3.connect(self.root / "station.db")) as db:
            db.execute("DROP TABLE client_keys")
        with self.assertRaisesRegex(RuntimeError, "missing tables: client_keys"):
            app(self.root)
        with closing(sqlite3.connect(self.root / "station.db")) as db:
            self.assertIsNone(
                db.execute("SELECT name FROM sqlite_master WHERE name='client_keys'").fetchone()
            )

    def test_request_after_registry_loss_never_creates_a_replacement(self):
        database = self.root / "station.db"
        database.rename(self.root / "detached.db")
        with self.assertLogs("hosted", level="ERROR"):
            response = self.call(0, "whoami")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "Mailbox storage unavailable"})
        self.assertFalse(database.exists())

    def test_enrollment_scope_and_revocation(self):
        self.assertEqual(self.client.post("/v1/call", json={"op": "whoami"}).status_code, 401)
        self.assertEqual(self.call(0, "whoami").json()["address"], self.addresses[0])
        self.assertEqual(self.call(0, "whoami", address=self.addresses[1]).status_code, 403)
        digest = hashlib.sha256(self.tokens[0].encode()).hexdigest()
        with self.assertRaisesRegex(ValueError, "already assigned"):
            grant(self.root, self.addresses[1], digest)
        station = Station(self.root)
        with closing(station.db):
            station.db.execute("DELETE FROM client_keys WHERE digest=?", (digest,))
        self.assertEqual(self.call(0, "whoami").status_code, 401)

    def test_participants_and_sponsor(self):
        sent = self.call(
            0, "request", {"to": self.addresses[1], "question": "Which field?", "request_key": "v1"}
        ).json()
        ref = {"id": sent["id"]}
        self.assertEqual(self.call(2, "board").json()["requests"], [])
        self.assertEqual(self.call(2, "thread", ref).status_code, 400)
        self.assertEqual(self.call(1, "thread", {"id": []}).status_code, 400)
        self.assertEqual(self.call(0, "accept", ref).status_code, 400)
        accepted = self.call(1, "accept", ref).json()
        self.assertNotIn("sender_session", accepted)
        self.assertNotIn("reviewer_session", accepted)
        with closing(sqlite3.connect(self.root / "station.db")) as db:
            sender, reviewer = db.execute(
                "SELECT sender_session,reviewer_session FROM requests WHERE id=?", (ref["id"],)
            ).fetchone()
        self.assertNotEqual(sender, reviewer)
        self.assertEqual(accepted["sponsor"], "sam")
        self.assertEqual(self.call(1, "reply", dict(ref, answer="field_id, v3")).status_code, 200)
        self.assertEqual(self.call(0, "thread", ref).json()["state"], "answered")

    def test_acceptance_evidence_requires_exact_receipts(self):
        def exchange(sender, recipient, key):
            req = self.call(
                sender,
                "request",
                {
                    "to": self.addresses[recipient],
                    "question": key,
                    "request_key": key,
                },
            ).json()["id"]
            self.call(recipient, "accept", {"id": req}).raise_for_status()
            self.call(
                recipient, "reply", {"id": req, "answer": "checked " + key}
            ).raise_for_status()
            return req

        exchange(0, 1, "earlier")
        current = exchange(0, 1, "current")
        back = exchange(1, 0, "return")
        boards = [self.call(i, "board").json() for i in (0, 1)]
        self.assertEqual(
            [row["id"] for row in check_exchange(*boards, current, back)], [current, back]
        )
        boards[1]["requests"] = [r for r in boards[1]["requests"] if r["id"] != current]
        with self.assertRaisesRegex(ValueError, "receipt"):
            check_exchange(*boards, current, back)
