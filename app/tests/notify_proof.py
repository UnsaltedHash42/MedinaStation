"""Observe real workstation notifications against a disposable loopback TLS host."""

import json
import os
import pty
import select
import signal
import subprocess
import sys
import time
import unittest
from uuid import uuid4

from https_proof import REVIEWER, ROOT, WRITER, HostedProfiles


class NotificationClient(HostedProfiles):
    marker = "private-" + uuid4().hex

    def watch(self, profile: str, *args: str, stdout=subprocess.PIPE) -> subprocess.Popen:
        process = self.enterContext(
            subprocess.Popen(
                [sys.executable, "-B", "remote.py", *args],
                cwd=ROOT,
                env=dict(self.env, MEDINA_CLIENT=str(self.root / profile)),
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=subprocess.PIPE,
                bufsize=0,
                start_new_session=True,
            )
        )
        self.addCleanup(self.stop_host, process)
        return process

    def read_until(self, fd: int, end: bytes, timeout: float = 5) -> bytes:
        # Bound partial lines as well as silence. Leave any following notice on the pipe.
        deadline = time.monotonic() + timeout
        output = bytearray()
        while not output.endswith(end):
            remaining = deadline - time.monotonic()
            self.assertTrue(
                remaining > 0 and select.select([fd], [], [], remaining)[0],
                "Listener did not update before the fallback poll",
            )
            chunk = os.read(fd, 1)
            self.assertTrue(chunk, "Listener exited before sending a notice")
            output.extend(chunk)
        self.assertNotIn(self.marker.encode(), output)
        return bytes(output)

    def notice(self, watcher: subprocess.Popen, timeout: float = 5) -> dict:
        data = json.loads(self.read_until(watcher.stdout.fileno(), b"\n", timeout))
        if data["event"] == "mail":
            self.assertEqual(set(data), {"event", "pending", "latest_reply", "version"})
            self.assertIsInstance(data["version"], str)
        else:
            self.assertEqual(data, {"event": "offline"})
        return data

    def mail(self, watcher: subprocess.Popen, pending: int, reply: str | None = None) -> str:
        # An accept can also change the mailbox before the reply reaches the sender.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            data = self.notice(watcher, max(0, deadline - time.monotonic()))
            if data.get("pending") == pending and data["latest_reply"] == reply:
                return data["version"]
        self.fail("Mailbox did not update before the fallback poll")


class NotificationExchange(NotificationClient):
    def test_request_reply_and_revocation(self) -> None:
        self.start_host()
        sam = self.watch("sam", "listen", "--json")
        alex = self.watch("alex", "--as", WRITER, "listen", "--json")
        empty = self.mail(sam, 0)
        self.mail(alex, 0)
        self.assertEqual(self.client("alex", "directory", "--listening"), [])

        thread = self.client("alex", "ask", REVIEWER, self.marker)["id"]
        self.assertNotEqual(self.mail(sam, 1), empty)
        (request,) = self.client("sam", "inbox")
        self.assertEqual((request["id"], request["state"]), (thread, "requested"))

        self.client("sam", "delegate", "lee")
        lee = self.watch("lee", "--as", REVIEWER, "listen", "--json")
        self.mail(lee, 1)
        self.client("sam", "revoke", "lee")
        self.assertGreater(lee.wait(timeout=10), 0)
        self.assertIn(b"Station access changed", lee.stderr.read())

        self.client("sam", "accept", thread)
        self.client("sam", "reply", thread, "Answer " + self.marker)
        self.mail(alex, 0, thread)
        self.mail(sam, 0)
        self.assertEqual(self.client("alex", "replies"), [{"id": thread, "reviewer": REVIEWER}])
        receipt = self.client("alex", "thread", thread)
        self.assertEqual(receipt["messages"][-1]["text"], "Answer " + self.marker)

    def test_restart_and_offline_catch_up(self) -> None:
        first = self.start_host()
        self.client("alex", "ask", REVIEWER, "First " + self.marker)
        sam = self.watch("sam", "listen", "--json")
        self.mail(sam, 1)
        self.stop_host(first)
        self.assertEqual(self.notice(sam), {"event": "offline"})

        # Leave Sam pointing at the stopped service until Alex has queued more work.
        self.profiles.remove("sam")
        self.start_host()
        self.client("alex", "ask", REVIEWER, "Second " + self.marker)
        endpoint = self.root / "sam" / "endpoint"
        replacement = endpoint.with_suffix(".new")
        replacement.write_bytes((self.root / "alex" / "endpoint").read_bytes())
        replacement.replace(endpoint)
        self.mail(sam, 2)
        self.assertEqual(len(self.client("sam", "inbox")), 2)

    def test_private_question_wakes_terminal(self) -> None:
        self.start_host()

        def submit(profile: str, *args: str) -> str:
            output = self.run_cli(
                sys.executable, "-B", "remote.py", *args, profile=profile, input_text=self.marker
            )
            return json.loads(output)["id"]

        note = submit("sam", "kb", "propose", "--title", "Hours", "--source", "Handbook")
        self.client("sam", "kb", "publish", note, "1")
        receipt = submit("alex", "consult", "propose", note, "1")
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        sam = self.watch("sam", "consult", "listen", stdout=slave)

        ready = self.read_until(master, b"\n")
        self.assertIn(b"[LISTENING]", ready)
        self.assertIn(b"0 pending", ready)
        self.assertIn(b"live", ready)
        self.client("alex", "consult", "send", receipt)
        self.assertIn(b"1 pending", self.read_until(master, receipt.encode()))
        self.client("alex", "consult", "cancel", receipt)
        self.read_until(master, b"0 pending")
        sam.send_signal(signal.SIGINT)
        self.assertEqual(sam.wait(timeout=10), 0)
        self.assertEqual(self.client("alex", "directory", "--listening"), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
