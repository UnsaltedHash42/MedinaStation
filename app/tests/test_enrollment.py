"""One-use invitations, named workstation keys, and standard-library CLI enrollment."""

import argparse
import hashlib
import io
import json
import secrets
import shutil
import ssl
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from https_proof import HostedProfiles
from oidc_fixture import issuer
from starlette.testclient import TestClient
from test_identity import CONFIG

import enrollment
import identity
from access import UnknownCredential, disable, provision
from demo import certificate
from hosted import app
from station import Station


class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.s = Station(self.root)
        self.addCleanup(self.s.db.close)
        self.s.register("docs/alex/writer", "Writer")
        self.cert = self.root / "public.crt"
        pem, self.key = certificate("127.0.0.1")
        self.cert.write_bytes(pem)
        self.parser = argparse.ArgumentParser()
        actions = self.parser.add_subparsers(dest="cmd")
        enrollment.add_commands(actions)
        identity.add_commands(actions)

    def issue(self, filename="join"):
        path = self.root / filename
        args = self.parser.parse_args(
            [
                "invite",
                "alex",
                "--endpoint",
                "https://127.0.0.1:8476",
                "--cert",
                str(self.cert),
                "--out",
                str(path),
            ]
        )
        with redirect_stdout(io.StringIO()) as stream:
            enrollment.run_command(self.s, args)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        bundle = json.loads(path.read_text())
        self.assertNotIn(bundle["token"], stream.getvalue())
        return bundle["token"], {
            "digest": secrets.token_hex(32),
            "manifest": enrollment._manifest(bundle),
        }

    def test_first_device_gets_named_access_only(self):
        token, payload = self.issue()
        key = secrets.token_hex(32)
        payload["digest"] = hashlib.sha256(key.encode()).hexdigest()
        with TestClient(app(self.root)) as client:

            def call(credential, operation, data):
                return client.post(
                    "/v1/call",
                    headers={"Authorization": "Bearer " + credential},
                    json={"op": operation, "args": data},
                )

            self.assertEqual(call(token, "mine", {}).status_code, 401)
            self.assertEqual(
                call(token, "enroll_device", dict(payload, person="sam")).status_code, 400
            )
            self.assertEqual(
                call(token, "enroll_device", dict(payload, manifest="0" * 64)).status_code, 401
            )
            self.assertEqual(call(token, "enroll_device", payload).status_code, 200)
            self.assertEqual(call(token, "enroll_device", payload).status_code, 401)
            self.assertEqual(call(key, "mine", {}).json()[0]["principal"], "alex")
        dump = "\n".join(self.s.db.iterdump())
        for secret in (token, key):
            self.assertNotIn(secret, dump)
        self.assertEqual(
            list(map(tuple, self.s.db.execute("SELECT action,subject FROM events ORDER BY seq"))),
            [("invite", "alex"), ("enroll", "alex")],
        )

    def test_concurrent_claims_have_one_winner(self):
        token, payload = self.issue()

        def claim(digest):
            candidate = Station(self.root, initialize=False)
            with closing(candidate.db):
                try:
                    enrollment.redeem(candidate, token, dict(payload, digest=digest))
                except UnknownCredential:
                    return False
                return True

        with ThreadPoolExecutor(max_workers=4) as workers:
            self.assertEqual(sum(workers.map(claim, [secrets.token_hex(32) for _ in range(4)])), 1)
        self.assertEqual(self.s.db.execute("SELECT count(*) FROM person_keys").fetchone()[0], 1)

    def test_invitation_replacement_expiry_and_cancellation(self):
        old = self.issue()
        with self.assertRaises(FileExistsError):
            self.issue()
        self.assertEqual(self.s.db.execute("SELECT count(*) FROM events").fetchone()[0], 1)
        current = self.issue("new")
        with self.assertRaises(UnknownCredential):
            enrollment.redeem(self.s, *old)
        self.s.db.execute("UPDATE enrollment_invites SET expires=unixepoch()")
        with self.assertRaises(UnknownCredential):
            enrollment.redeem(self.s, *current)
        pending = self.issue("pending")
        enrollment.run_command(self.s, self.parser.parse_args(["invite", "alex", "--cancel"]))
        with self.assertRaises(UnknownCredential):
            enrollment.redeem(self.s, *pending)

    def test_existing_key_and_offboarding(self):
        token, payload = self.issue()
        provision(self.root, payload["digest"], person="alex")
        with self.assertRaises(ValueError):
            enrollment.redeem(self.s, token, payload)
        disable(self.s, "alex")
        with self.assertRaises(PermissionError):
            enrollment.redeem(self.s, token, payload)
        with self.assertRaises(ValueError):
            self.issue("replacement")

    def test_suspension_invalidates_outstanding_invite(self):
        token, payload = self.issue()

        def admin(*args):
            identity.run_command(self.s, self.parser.parse_args(["identity", *args]))

        config = self.root / "oidc.json"
        config.write_text(json.dumps(CONFIG))
        admin("configure", str(config))
        with self.assertRaises(PermissionError):
            enrollment.redeem(self.s, token, payload)
        admin("link", "alex", "alex-sub")
        admin("suspend", "alex")
        admin("resume", "alex")
        with self.assertRaises(UnknownCredential):
            enrollment.redeem(self.s, token, payload)

    def test_reject_untrusted_inputs_before_connect(self):
        self.issue()
        source = self.root / "join"
        target = self.root / "new"
        bundle = json.loads(source.read_text())
        for endpoint in (
            "http://localhost",
            "https://x@localhost",
            "https://localhost/p",
            "https://host?x=2",
            "https://[::1]other-host",
        ):
            source.write_text(json.dumps(dict(bundle, endpoint=endpoint)))
            with self.assertRaises(ValueError):
                enrollment.connect(target, source)
        self.cert.write_bytes(self.cert.read_bytes() + self.key)
        with self.assertRaisesRegex(ValueError, "public PEM"):
            self.issue("wrong")
        self.assertFalse((self.root / "wrong").exists())
        source.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "private"):
            enrollment.connect(target, source)
        self.assertFalse(target.exists())
        target.mkdir()
        (target / "client.key").write_text("preserve")
        with self.assertRaisesRegex(ValueError, "never replaced"):
            enrollment.connect(target, source)
        self.assertEqual((target / "client.key").read_text(), "preserve")

    def test_lost_response_preserves_the_registered_key(self):
        self.issue()
        home = self.root / "device"
        with patch("enrollment.HTTPSConnection") as client:
            connection = client.return_value

            def register(method, path, body, headers):
                token = headers["Authorization"].removeprefix("Bearer ")
                enrollment.redeem(self.s, token, json.loads(body)["args"])

            connection.request.side_effect = register
            connection.getresponse.side_effect = ConnectionResetError
            with self.assertRaisesRegex(ValueError, "outcome unknown"):
                enrollment.connect(home, self.root / "join")
        digest = hashlib.sha256((home / "client.key").read_bytes()).hexdigest()
        row = self.s.db.execute(
            "SELECT person FROM person_keys WHERE digest=?", (digest,)
        ).fetchone()
        self.assertEqual(row["person"], "alex")

    def test_local_write_failure_leaves_invitation_retryable(self):
        self.issue()
        home = self.root / "device"
        with patch("enrollment.HTTPSConnection") as client:
            conn = client.return_value
            with (
                patch("enrollment.os.fsync", side_effect=[None, None, OSError("write failed")]),
                self.assertRaisesRegex(OSError, "write failed"),
            ):
                enrollment.connect(home, self.root / "join")
            conn.request.assert_not_called()
            self.assertFalse(home.exists())
            response = conn.getresponse.return_value
            response.status = 401
            with self.assertRaisesRegex(PermissionError, "denied"):
                enrollment.connect(home, self.root / "join")
            self.assertFalse(home.exists())

    def test_invalid_confirmation_keeps_the_workstation_key(self):
        self.issue()
        home = self.root / "device"
        with patch("enrollment.HTTPSConnection") as client:
            response = client.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(
                {"person": "alex", "device": "-" * 36, "login_required": False}
            ).encode()
            with self.assertRaisesRegex(ValueError, "outcome unknown"):
                enrollment.connect(home, self.root / "join")
        self.assertTrue((home / "client.key").is_file())


@unittest.skipUnless(shutil.which("openssl"), "Loopback TLS proof needs openssl")
class EnrollmentCLI(HostedProfiles):
    def test_connect_and_oidc(self):
        provider = self.enterContext(issuer(self.root, host=self.bind))
        self.env["SSL_CERT_FILE"] = str(provider.ca)
        self.start_host()
        endpoint = (self.root / "alex" / "endpoint").read_text()

        def issue(name):
            path = self.root / name
            self.run_cli(
                *self.host,
                "invite",
                "alex",
                "--endpoint",
                endpoint,
                "--cert",
                str(self.cert),
                "--out",
                str(path),
            )
            return path

        invite = issue("plain.invite")
        pem, _ = certificate("127.0.0.1")
        wrong = self.root / "wrong.invite"
        wrong.write_text(
            json.dumps(dict(json.loads(invite.read_text()), certificate=pem.decode()))
        )
        wrong.chmod(0o600)
        with self.assertRaises(ssl.SSLCertVerificationError):
            enrollment.connect(self.root / "wrong-device", wrong)
        self.assertFalse((self.root / "wrong-device").exists())
        result = self.client("other", "connect", str(invite))
        self.assertFalse(result["login_required"])
        self.assertEqual(self.client("other", "whoami")["principal"], "alex")
        home = self.root / "other"
        self.assertEqual(home.stat().st_mode & 0o777, 0o700)
        for path in ("client.key", "server.crt", "endpoint"):
            self.assertEqual((home / path).stat().st_mode & 0o777, 0o600)
        self.client("replay", "connect", str(invite), denied=401)
        self.assertFalse((self.root / "replay").exists())
        self.run_cli(*self.host, "identity", "revoke-device", result["device"])
        self.client("other", "mine", denied=401)

        config = self.root / "oidc.json"
        config.write_text(json.dumps(provider.config))
        self.run_cli(*self.host, "identity", "configure", str(config))
        self.run_cli(*self.host, "identity", "link", "alex", "alex-sub")
        invite = issue("oidc.invite")
        signed_in = self.run_cli(
            sys.executable,
            "-B",
            "tests/scripted_browser.py",
            provider.config["authorization_endpoint"],
            provider.config["redirect_uri"],
            "connect",
            str(invite),
            "--login",
            profile="browser",
        )
        self.assertEqual(json.loads(signed_in)["person"], "alex")
        self.assertEqual(self.client("browser", "whoami")["principal"], "alex")
