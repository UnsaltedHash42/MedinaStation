"""Exercise HTTPS, PKCE, two identities and a metered handoff with a synthetic issuer."""

import json
import sys

from https_proof import HostedProfiles
from oidc_fixture import issuer
from test_shared_omp import MODEL, model_fixture


class EnterpriseProof(HostedProfiles):
    def browser_client(self, person, *args, denied=None):
        config = self.provider.config
        result = self.run_cli(
            sys.executable,
            "-B",
            "tests/scripted_browser.py",
            config["authorization_endpoint"],
            config["redirect_uri"],
            *args,
            profile=person,
            denied=denied,
        )
        return json.loads(result) if denied is None else None

    def test_identity_and_control(self):
        self.provider = self.enterContext(issuer(self.root, host=self.bind))
        self.env["SSL_CERT_FILE"] = str(self.provider.ca)
        config = self.root / "issuer.json"
        config.write_text(json.dumps(self.provider.config))
        home = self.root / "omp"
        requests = self.enterContext(model_fixture(home))
        options = ("--omp-home", str(home), "--omp-model", MODEL)
        first = self.start_host(*options)
        self.client("alex", "whoami")

        def admin(*cmd):
            return self.run_cli(*self.host, *cmd)

        admin("identity", "configure", str(config))
        for person in ("alex", "sam"):
            admin("identity", "link", person, person + "-sub")
            self.client(person, "whoami", denied=401)
            self.client(person, "desk", denied=401)
        self.browser_client("lee", "login", denied=403)
        self.browser_client("sam", "login", denied=401)

        self.assertEqual(self.browser_client("alex", "login")["person"], "alex")
        self.provider.subject = "sam-sub"
        self.assertEqual(self.browser_client("sam", "login")["person"], "sam")
        admin("budget", "set", "--person", "sam", "--turns", "1")
        admin("budget", "set", "--project", "docs", "--turns", "2")
        chat = self.client("alex", "session", "new", "Release notes")
        sid = chat["id"]
        first_receipt = self.client("alex", "session", "send", sid, "Draft a heading.")
        self.client("alex", "session", "offer", sid, "sam")
        audit_anchor = self.root / "anchor.json"
        audit_anchor.write_text(admin("audit-checkpoint"))
        self.stop_host(first)
        self.start_host(*options, "--require-oidc", "--audit-anchor", str(audit_anchor))
        self.client("lee", "session", "list", denied=401)
        desk = self.client("sam", "desk", "--actionable", "--project", "docs")
        self.assertEqual([(item["id"], item["action"]) for item in desk["items"]], [(sid, "take")])
        self.assertNotIn("Draft a heading.", json.dumps(desk))
        taken = self.browser_client("sam", "session", "take", sid)
        self.assertEqual(taken["controller"], "sam")
        self.assertEqual(taken["omp_id"], first_receipt["omp_id"])
        self.client("alex", "session", "send", sid, "Wrong writer", denied=403)
        admin("budget", "pause")
        self.client("sam", "session", "send", sid, "Paused", denied=429)
        admin("budget", "resume")
        args = ("session", "send", sid, "Revise the heading.", "--key", "sam-first")
        receipt = self.client("sam", *args)
        self.assertEqual(receipt, self.client("sam", *args))
        self.assertEqual([turn["sponsor"] for turn in receipt["turns"]], ["alex", "sam"])
        self.client("sam", "session", "send", sid, "Over limit", denied=429)
        self.assertEqual(len(requests), 2)
        admin("identity", "suspend", "sam")
        self.client("sam", "desk", denied=401)
        self.browser_client("sam", "login", denied=403)
        self.client("alex", "session", "revoke", sid, "sam")
        self.provider.subject = "alex-sub"
        self.browser_client("alex", "session", "take", sid)
        self.client("alex", "session", "send", sid, "Over project limit", denied=429)
        self.assertEqual(len(requests), 2)
        self.client("alex", "logout")
        self.client("alex", "mine", denied=401)
        self.assertFalse((self.root / "alex" / "login.key").exists())
        audit = admin("audit-export")
        events = [json.loads(line) for line in audit.splitlines()]
        starts = [row for row in events if row["action"] == "session_turn_started"]
        self.assertEqual([s["actor"] for s in starts], ["alex", "sam"])
        self.assertEqual(len({s["device"] for s in starts}), 2)
        self.assertNotIn("sam-sub", audit)
        self.assertNotIn("Revise the heading.", audit)
        self.assertTrue(
            json.loads(admin("audit-verify", "--against", str(audit_anchor)))["verified"]
        )
        print(
            "Verified browser redirect, OIDC, fresh takeover, desk, UTC limits, suspension and checkpoint."
        )
