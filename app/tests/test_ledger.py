"""Audit metadata integrity and host-side paging with synthetic registry events."""

import argparse
import hashlib
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import ledger
from station import Station


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.station = Station(Path(self.enterContext(TemporaryDirectory())))
        self.db = self.station.db
        self.addCleanup(self.db.close)
        self.parser = argparse.ArgumentParser()
        ledger.add_commands(self.parser.add_subparsers(dest="cmd", required=True))

    def command(self, *flags):
        args = self.parser.parse_args(flags)
        output = io.StringIO()
        with redirect_stdout(output):
            ledger.run_command(self.station, args)
        return [json.loads(line) for line in output.getvalue().splitlines()]

    def add(self, actor):
        self.station.principal = actor
        self.station.device = "device-id"
        self.station.record("request", "docs/alex/writer", session="private-label")

    def seed(self):
        with self.station.transaction():
            self.db.execute("DROP TABLE event_hashes")
            self.db.execute("""INSERT INTO events(actor,action,session)
                VALUES('alex','request','private-label'),('lee','accept','private-label')""")
            ledger.migrate(self.db)
            self.add("sam")

    def test_legacy_backfill_and_incremental_export(self):
        self.seed()
        page = self.command("audit-export", "--limit", "2")
        self.assertEqual([r["seq"] for r in page], [1, 2])
        self.assertNotIn("private-label", json.dumps(page))
        self.assertNotIn("session", page[0])
        self.assertEqual(page[0]["session_sha256"], hashlib.sha256(b"private-label").hexdigest())
        page.extend(self.command("audit-export", "--after", "2"))
        previous = ledger.GENESIS
        for event in page:
            self.assertEqual(event["previous"], previous)
            digest = event.pop("digest")
            raw = json.dumps(event, sort_keys=True, separators=(",", ":")).encode()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
            previous = digest
        self.assertEqual(
            self.command("audit-checkpoint"), [{"seq": 3, "version": 1, "digest": previous}]
        )
        self.assertEqual(self.command("audit-export", "--after", "3"), [])
        for option, value in [
            ("--after", "-1"),
            ("--after", "4"),
            ("--limit", "0"),
            ("--limit", "1001"),
        ]:
            with self.assertRaises(ValueError):
                self.command("audit-export", option, value)

    def test_modification_and_deletion(self):
        self.seed()
        for sql in [
            "UPDATE events SET device='other' WHERE seq=2",
            "UPDATE events SET session='other' WHERE seq=2",
            "UPDATE event_hashes SET digest='invalid' WHERE seq=2",
            "DELETE FROM event_hashes WHERE seq=2",
            "DELETE FROM event_hashes WHERE seq=2; DELETE FROM events WHERE seq=2",
            "UPDATE events SET action=x'00' WHERE seq=3",
        ]:
            with self.subTest(sql=sql):
                self.db.execute("BEGIN")
                for statement in sql.split("; "):
                    self.db.execute(statement)
                with self.assertRaisesRegex(ValueError, "sequence"):
                    ledger.verify(self.db)
                self.db.rollback()
        self.db.execute("UPDATE events SET actor='different' WHERE seq=3")
        with self.assertRaisesRegex(ValueError, "sequence 3"):
            self.command("audit-checkpoint")
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaisesRegex(ValueError, "sequence 3"):
            ledger.run_command(self.station, self.parser.parse_args(["audit-export"]))
        self.assertEqual(out.getvalue(), "")

    def test_independent_checkpoint_detects_rollback_and_rewrite(self):
        self.seed()
        checkpoint = Path(self.enterContext(TemporaryDirectory())) / "anchor.json"
        checkpoint.write_text(json.dumps(self.command("audit-checkpoint")[0]))
        check = ("audit-verify", "--against", str(checkpoint))
        with self.station.transaction():
            self.add("alex")
        self.assertEqual(self.command(*check)[0]["seq"], 4)
        self.db.execute("DELETE FROM event_hashes WHERE seq>2")
        self.db.execute("DELETE FROM events WHERE seq>2")
        self.assertTrue(self.command("audit-verify")[0]["verified"])
        with self.assertRaisesRegex(ValueError, "ends before"):
            self.command(*check)
        with self.station.transaction():
            self.add("different")
        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.command(*check)

    def test_invalid_checkpoint_never_skips_check(self):
        self.seed()
        checkpoint = Path(self.enterContext(TemporaryDirectory())) / "anchor.json"
        original = self.command("audit-checkpoint")[0]
        for raw in ["{}", "null", "not-json", " " * 4097, json.dumps(dict(original, seq=True))]:
            checkpoint.write_text(raw)
            with self.assertRaisesRegex(ValueError, "checkpoint"):
                self.command("audit-verify", "--against", str(checkpoint))

    def test_atomic_failure_and_missing_previous_hash(self):
        empty = self.command("audit-checkpoint")
        with self.assertRaisesRegex(RuntimeError, "abort"), self.station.transaction():
            self.add("alex")
            raise RuntimeError("abort")
        self.assertEqual(self.command("audit-checkpoint"), empty)
        with self.assertRaisesRegex(RuntimeError, "transaction"):
            self.add("alex")
        self.db.execute("INSERT INTO events(action) VALUES('untracked')")
        with self.assertRaisesRegex(ValueError, "sequence 1"), self.station.transaction():
            self.add("sam")
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 1)
