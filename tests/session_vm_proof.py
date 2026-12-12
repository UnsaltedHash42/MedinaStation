"""Run Sam's side of the HTTPS proofs on a disposable, host-only macOS Tart guest."""

import ipaddress
import os
import subprocess
import sys
import unittest
from uuid import uuid4

import enterprise_proof
import https_proof
import knowledge_proof
import session_proof

CLIENT_FILES = (
    "remote.py",
    "signin.py",
    "knowledge_client.py",
    "wiki_bridge.py",
    "tests/scripted_browser.py",
)


class TwoWorkstations(
    session_proof.SessionHandoff,
    https_proof.HostedExchange,
    enterprise_proof.EnterpriseProof,
    knowledge_proof.KnowledgeExchange,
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
        for name in CLIENT_FILES:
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

    def wiki_for_sam(self, root) -> str:
        directory = f"{self.guest}/pages/tools"
        subprocess.run([*self.tart, "/bin/mkdir", "-p", directory], check=True, timeout=30)
        self.addCleanup(
            subprocess.run,
            [*self.tart, "/bin/rmdir", directory, f"{self.guest}/pages"],
            check=True,
            timeout=30,
        )
        page = "pages/tools/example.md"
        self.addCleanup(
            subprocess.run,
            [*self.tart, "/bin/rm", "-f", f"{self.guest}/{page}"],
            check=True,
            timeout=30,
        )
        self.copy_guest(page, (root / page).read_bytes())
        return self.guest

    def cleanup_guest(self) -> None:
        files = (
            *(source.split("/")[-1] for source in CLIENT_FILES),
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

    def run_cli(self, *cmd, profile=None, denied=None, input_text=None):
        if profile != "sam":
            return super().run_cli(*cmd, profile=profile, denied=denied, input_text=input_text)
        self.assertEqual(cmd[:2], (sys.executable, "-B"))
        self.assertIn(cmd[2], ("remote.py", "tests/scripted_browser.py"))
        script = cmd[2].split("/")[-1]
        # Generate the key in the guest. Only the enrollment digest crosses back.
        return super().run_cli(
            "tart",
            "exec",
            *(["-i"] if input_text is not None else []),
            self.vm,
            "/usr/bin/env",
            "-i",
            f"MEDINA_CLIENT={self.guest}",
            f"SSL_CERT_FILE={self.guest}/issuer.crt",
            "/usr/bin/python3",
            "-B",
            f"{self.guest}/{script}",
            *cmd[3:],
            denied=denied,
            input_text=input_text,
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
