import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_relay import PeerClient

from medina_cli import tool
from station import Station


class ReviewTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.station = Station(self.root)
        self.addCleanup(self.station.db.close)
        self.writer = "docs/alex/writer"
        self.reviewer = "schema/sam/reviewer"
        self.other = "docs/alex/second"
        for address in [self.writer, self.reviewer, self.other]:
            self.station.register(address, "specialist")

    def send(self):
        return self.station.request(
            self.writer, "session-a", self.reviewer, "Review rev 3", "revision"
        )

    def test_restart_and_idempotency(self):
        question = self.send()
        restarted = Station(self.root)
        self.addCleanup(restarted.db.close)
        thread_id = self.send()["id"]
        self.assertEqual(thread_id, question["id"])
        self.assertEqual([question], restarted.reviews(self.reviewer, incoming=True))
        self.assertIsNone(question["sponsor"])
        for _ in range(2):
            accepted = restarted.respond(self.reviewer, "session-b", thread_id)
            self.assertEqual(accepted["sponsor"], "sam")
        for _ in range(2):
            answer = restarted.respond(self.reviewer, "session-b", thread_id, "revision_id at v3")
        self.assertEqual(len(answer["messages"]), 2)
        self.assertEqual(answer["messages"][1]["reply_to"], question["messages"][0]["id"])
        self.assertEqual(restarted.reviews(self.reviewer, incoming=True), [])
        self.assertEqual(self.station.thread(self.writer, thread_id), answer)
        with self.assertRaises(ValueError):
            restarted.respond(self.reviewer, "session-b", thread_id, "different")

    def test_boundaries(self):
        req = self.send()["id"]
        for op in [
            lambda: self.station.thread(self.other, req),
            lambda: self.station.respond(self.writer, "session-a", req),
            lambda: self.station.respond(self.reviewer, "session-b", req, "premature"),
            lambda: self.station.respond(self.reviewer, "session-a", req),
            lambda: self.station.request(
                self.writer, "session-a", self.reviewer, "other", "revision"
            ),
        ]:
            with self.assertRaises(ValueError):
                op()
        self.assertEqual(self.station.reviews(self.other), [])

    def test_null_reply_never_accepts_a_review(self):
        req = self.send()["id"]
        with self.assertRaises(ValueError):
            tool(self.station, self.reviewer, "session-b", "reply", {"id": req, "answer": None})
        record = self.station.thread(self.writer, req)
        self.assertEqual(record["state"], "requested")
        self.assertIsNone(record["sponsor"])

    def test_mailbox_commit_then_crash(self):
        send = PeerClient.send

        def write_then_fail(client, *args, **kwargs):
            send(client, *args, **kwargs)
            raise OSError("fixture interruption after Relay committed")

        with patch.object(PeerClient, "send", write_then_fail), self.assertRaises(OSError):
            self.send()
        req = self.send()["id"]
        self.station.respond(self.reviewer, "session-b", req)
        with patch.object(PeerClient, "send", write_then_fail), self.assertRaises(OSError):
            self.station.respond(self.reviewer, "session-b", req, "document reviewed")
        self.assertEqual(len(self.station.thread(self.writer, req)["messages"]), 2)

    def test_failed_mailbox_does_not_block_another_thread(self):
        with (
            patch.object(PeerClient, "send", side_effect=OSError("fixture offline")),
            self.assertRaises(OSError),
        ):
            self.send()
        # A broken individual mailbox remains visible while independent work proceeds.
        (directory,) = [p for p in self.root.iterdir() if p.is_dir()]
        (directory / "config.json").rename(directory / "saved")
        good = self.station.request(
            self.other, "other-session", self.reviewer, "Different request", "key"
        )
        self.assertEqual(good["state"], "requested")
        view = self.station.reviews(self.reviewer, incoming=True)
        self.assertEqual([item["mail_unavailable"] for item in view], [False, True])
        (directory / "saved").rename(directory / "config.json")
        self.assertTrue(all(item["state"] == "requested" for item in self.station.reviews()))

    def test_competing_acceptances(self):
        req = self.send()["id"]

        def accept(session):
            other = Station(self.root)
            try:
                return other.respond(self.reviewer, session, req)["reviewer_session"]
            except ValueError:
                return None
            finally:
                other.db.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(accept, ["one", "two"]))
        self.assertEqual(results.count(None), 1)
