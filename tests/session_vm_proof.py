"""Run Sam's side of the HTTPS proofs on a disposable, host-only macOS Tart guest."""

import ipaddress
import os
import subprocess
import sys
import unittest
from uuid import uuid4

import enterprise_proof
import https_proof
import session_proof


class TwoWorkstations(
    session_proof.SessionHandoff, https_proof.HostedExchange, enterprise_proof.EnterpriseProof
):
    def setUp(self) -> None:
        address = ipaddress.IPv4Address(os.environ["MEDINA_TEST_HOST"])
        if not address.is_private or address.is_loopback or address.is_unspecified:
            self.fail("Choose a private host-only interface address")
        self.bind = str(address)
        self.vm = os.environ["MEDINA_TEST_VM"]
        self.guest = "/tmp/medina-session-" + uuid4().hex
        self.tart = ["tart", "exec", self.vm]
        subprocess.run([*self.tart, "/bin/mkdir", "-m", "700", self.guest], check=True, timeout=30)
        self.addCleanup(self.cleanup_guest)
        for name in ("remote.py", "signin.py", "tests/scripted_browser.py"):
            source = https_proof.ROOT / name
            self.copy_guest(source.name, source.read_bytes())
        super().setUp()
        self.copy_guest("server.crt", self.cert.read_bytes())
        print("Sam enrolled in the guest. Alex and the HTTPS host run on the Mac.")

    def copy_guest(self, name: str, content: bytes) -> None:
        subprocess.run(
            ["tart", "exec", "-i", self.vm, "/usr/bin/tee", f"{self.guest}/{name}"],
            input=content,
            stdout=subprocess.DEVNULL,
            check=True,
            timeout=30,
        )

    def cleanup_guest(self) -> None:
        files = (
            "remote.py",
            "signin.py",
            "scripted_browser.py",
            "server.crt",
            "issuer.crt",
            "client.key",
            "login.key",
            "endpoint",
        )
        subprocess.run(
            [*self.tart, "/bin/rm", "-f", *(f"{self.guest}/{name}" for name in files)],
            check=True,
            timeout=30,
        )
        subprocess.run([*self.tart, "/bin/rmdir", self.guest], check=True, timeout=30)

    def run_cli(self, *cmd, profile=None, denied=None):
        if profile != "sam":
            return super().run_cli(*cmd, profile=profile, denied=denied)
        self.assertEqual(cmd[:2], (sys.executable, "-B"))
        self.assertIn(cmd[2], ("remote.py", "tests/scripted_browser.py"))
        script = cmd[2].split("/")[-1]
        # Generate the key in the guest. Only the enrollment digest crosses back.
        return super().run_cli(
            *self.tart,
            "/usr/bin/env",
            "-i",
            f"MEDINA_CLIENT={self.guest}",
            f"SSL_CERT_FILE={self.guest}/issuer.crt",
            "/usr/bin/python3",
            "-B",
            f"{self.guest}/{script}",
            *cmd[3:],
            denied=denied,
        )

    def enroll(self, profile, person):
        if profile == "sam":
            (self.root / profile).mkdir()
        return super().enroll(profile, person)

    def start_host(self, *options):
        if hasattr(self, "provider"):
            self.copy_guest("issuer.crt", self.provider.ca.read_bytes())
        server = super().start_host(*options)
        self.copy_guest("endpoint", (self.root / "sam" / "endpoint").read_bytes())
        return server


if __name__ == "__main__":
    unittest.main(verbosity=2)
