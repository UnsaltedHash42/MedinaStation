"""Run three independent CLI profiles against a disposable loopback HTTPS host."""

import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hosted_exchange import check_exchange

ROOT = Path(__file__).resolve().parents[1]
WRITER = "docs/alex/writer"
REVIEWER = "schema/sam/reviewer"
SCRIBE = "release/lee/scribe"


class HostedProfiles(unittest.TestCase):
    bind = "127.0.0.1"

    def setUp(self) -> None:
        sandbox = TemporaryDirectory(prefix="medina-https-")
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name)
        self.state = self.root / "registry"
        self.host = [sys.executable, "-B", "hosted.py", "--state", str(self.state)]
        self.env = dict(os.environ, UV_OFFLINE="1")
        self.env.pop("MEDINA_ADDRESS", None)
        self.env.pop("MEDINA_MAIL_TOKEN", None)
        self.env.pop("MEDINA_KNOWLEDGE_TOKEN", None)
        self.cert = self.root / "server.crt"
        self.key = self.root / "server.key"
        config = self.root / "tls.cnf"
        config.write_text(
            "[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=ext\n"
            f"[dn]\nCN=localhost\n[ext]\nsubjectAltName=IP:{self.bind}\n"
        )
        self.run_cli(
            "openssl",
            "req",
            "-x509",
            "-nodes",
            "-newkey",
            "rsa:2048",
            "-days",
            "1",
            "-config",
            str(config),
            "-keyout",
            str(self.key),
            "-out",
            str(self.cert),
        )
        self.profiles = []
        for address, role in [(WRITER, "Writer"), (REVIEWER, "Reviewer"), (SCRIBE, "Scribe")]:
            self.run_cli("../medina", "--state", str(self.state), "register", address, role)
            person = address.split("/")[1]
            self.enroll(person, person)

    def run_cli(
        self,
        *cmd: str,
        profile: str | None = None,
        denied: int | None = None,
        input_text: str | None = None,
    ) -> str:
        env = (
            self.env if profile is None else dict(self.env, MEDINA_CLIENT=str(self.root / profile))
        )
        result = subprocess.run(
            cmd,
            input=input_text,
            check=False,
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if denied is None:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, "Expected the server to deny this operation")
            self.assertRegex(result.stderr, rf"\b{denied}\b")
        return result.stdout.strip()

    def enroll(self, profile: str, person: str) -> str:
        digest = self.run_cli(sys.executable, "-B", "remote.py", "enroll", profile=profile)
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.run_cli(*self.host, "enroll", person, digest)
        shutil.copyfile(self.cert, self.root / profile / "server.crt")
        self.profiles.append(profile)
        return digest

    def start_host(self, *options: str) -> subprocess.Popen:
        log = self.root / "host.log"
        with log.open("w") as output:
            server = subprocess.Popen(
                [
                    *self.host,
                    "serve",
                    "--bind",
                    self.bind,
                    "--port",
                    "0",
                    "--cert",
                    str(self.cert),
                    "--key",
                    str(self.key),
                    *options,
                ],
                cwd=ROOT,
                env=self.env,
                stdout=output,
                stderr=subprocess.STDOUT,
            )
        self.addCleanup(self.stop_host, server)
        # Let the OS pick the port. A second test process can run at the same time.
        deadline = time.monotonic() + 15
        while server.poll() is None and time.monotonic() < deadline:
            bound = re.search(rf"https://{re.escape(self.bind)}:[1-9]\d*", log.read_text())
            if bound:
                for profile in self.profiles:
                    (self.root / profile / "endpoint").write_text(bound.group())
                return server
            time.sleep(0.05)
        self.fail("HTTPS server failed to start\n" + log.read_text())

    @staticmethod
    def stop_host(server: subprocess.Popen) -> None:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()

    def client(self, profile: str, *args: str, denied: int | None = None) -> dict | list | None:
        output = self.run_cli(
            sys.executable, "-B", "remote.py", "--json", *args, profile=profile, denied=denied
        )
        return json.loads(output) if denied is None else None


class HostedExchange(HostedProfiles):
    def test_exchange(self) -> None:
        extra_key = self.enroll("lee-tablet", "lee")
        first = self.start_host()
        for person, address in (("alex", WRITER), ("sam", REVIEWER), ("lee", SCRIBE)):
            identity = self.client(person, "whoami")
            self.assertEqual((identity["principal"], identity["address"]), (person, address))
        self.client("lee", "--as", REVIEWER, "team", denied=403)
        key = uuid4().hex
        ask = ("ask", REVIEWER, "What is the new field?", "--key", key)
        sent = self.client("alex", *ask)
        self.assertEqual(sent["state"], "requested")
        self.stop_host(first)

        self.start_host()
        forward_id = sent["id"]
        self.assertEqual(self.client("alex", *ask)["id"], forward_id)
        self.assertEqual([row["id"] for row in self.client("sam", "inbox")], [forward_id])
        self.assertEqual(self.client("lee", "team")["requests"], [])
        self.client("sam", "accept", forward_id)
        field = "field_" + uuid4().hex
        self.client("sam", "reply", forward_id, field)
        reverse_id = self.client("sam", "ask", WRITER, "What is the release label?")["id"]
        self.client("alex", "accept", reverse_id)
        release = "release_" + uuid4().hex
        self.client("alex", "reply", reverse_id, release)
        forward, reverse = check_exchange(
            self.client("alex", "team"), self.client("sam", "team"), forward_id, reverse_id
        )
        self.assertEqual(forward["messages"][1]["text"], field)
        self.assertEqual(reverse["messages"][1]["text"], release)
        self.assertEqual((forward["accepted_by"], reverse["accepted_by"]), ("sam", "alex"))

        delegated = self.client("alex", "ask", REVIEWER, "Review the change log")["id"]
        self.client("sam", "accept", delegated)
        self.client("sam", "delegate", "lee")
        handoff = self.client("sam", "handoff", delegated, "lee")
        self.assertEqual(handoff["assigned_to"], "lee")
        self.client("sam", "reply", delegated, "Stale reply", denied=403)
        as_reviewer = ("--as", REVIEWER)
        self.assertEqual(
            {row["address"]: row["access"] for row in self.client("lee", "mine")},
            {SCRIBE: "owner", REVIEWER: "delegate"},
        )
        self.client("lee", *as_reviewer, "delegate", "alex", denied=403)
        self.client("lee", *as_reviewer, "accept", delegated)
        self.client("lee", *as_reviewer, "reply", delegated, "Looks good")
        receipt = self.client("alex", "thread", delegated)
        self.assertEqual(receipt["reviewer"], REVIEWER)
        self.assertEqual(receipt["messages"][1]["text"], "Looks good")
        self.assertEqual((receipt["accepted_by"], receipt["sponsor"]), ("lee", "lee"))
        self.client("sam", "revoke", "lee")
        self.client("lee", *as_reviewer, "thread", delegated, denied=403)
        self.assertEqual([row["address"] for row in self.client("lee", "mine")], [SCRIBE])

        self.assertEqual(self.client("lee-tablet", "whoami")["principal"], "lee")
        self.run_cli(*self.host, "revoke", extra_key)
        self.client("lee-tablet", "whoami", denied=401)
        self.assertEqual(self.client("lee", "whoami")["principal"], "lee")
        self.client("sam", "delegate", "lee")
        self.run_cli(*self.host, "disable", "lee")
        self.client("lee", "whoami", denied=401)
        self.client("lee", *as_reviewer, "team", denied=401)
        self.assertEqual(self.client("sam", "thread", delegated), receipt)
        print(f"Verified both owner receipts {forward_id} and {reverse_id}")
        print(f"Verified delegate receipt {delegated}, revocation and offboarding")


class MailRecovery(HostedProfiles):
    def test_cold_restore_preserves_mail_and_revocation(self) -> None:
        server = self.start_host()
        ticket = self.client("alex", "ask", REVIEWER, "Which field?")["id"]
        self.client("sam", "accept", ticket)
        self.client("sam", "reply", ticket, "revision_id")
        receipt = self.client("alex", "thread", ticket)
        self.client("sam", "delegate", "lee")
        self.client("lee", "--as", REVIEWER, "thread", ticket)
        self.stop_host(server)
        stale = shutil.copytree(self.state, self.root / "before-revocation")

        server = self.start_host()
        self.client("sam", "revoke", "lee")
        self.stop_host(server)
        anchor = self.root / "checkpoint.json"
        anchor.write_text(self.run_cli(*self.host, "audit-checkpoint"))
        old = subprocess.run(
            [*self.host[:-1], str(stale), "audit-verify", "--against", str(anchor)],
            check=False,
            env=self.env,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertNotEqual(old.returncode, 0)
        self.assertIn("ends before the trusted checkpoint", old.stderr)

        # Force all mail reads through the restored files, even if a path was cached.
        restored = shutil.copytree(self.state, self.root / "restored")
        self.state.rename(self.root / "original")
        self.host[-1] = str(restored)
        self.start_host("--audit-anchor", str(anchor))
        self.assertEqual(self.client("alex", "thread", ticket), receipt)
        self.assertEqual(self.client("sam", "thread", ticket), receipt)
        self.client("lee", "--as", REVIEWER, "thread", ticket, denied=403)


@contextmanager
def temporary_host() -> Iterator[HostedExchange]:
    """Provide the disposable TLS service and named profiles to the OMP proof."""
    host = HostedExchange()
    try:
        host.setUp()
        host.start_host()
        yield host
    finally:
        host.doCleanups()


if __name__ == "__main__":
    unittest.main(verbosity=2)
