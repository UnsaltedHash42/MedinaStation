"""Disposable TLS registry with real OMP clients and scripted loopback providers."""

import json
import os
import pty
import select
import signal
import subprocess
import sys
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

import omp_proof
from https_proof import REVIEWER, ROOT, HostedProfiles
from test_shared_omp import MODEL, model_fixture

QUESTION = "Which day should I record?"
OPTIONS = ("--model", MODEL, "--funding", "local")


class KnowledgeExchange(HostedProfiles):
    def test_receiver_directory_and_disconnect(self):
        self.start_host()
        self.assertEqual(self.client("sam", "directory", "--listening"), [])
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        listener = subprocess.Popen(
            [sys.executable, "-B", "remote.py", "consult", "listen"],
            cwd=ROOT,
            env=dict(self.env, MEDINA_CLIENT=str(self.root / "alex")),
            stdout=slave,
            stderr=slave,
            stdin=subprocess.DEVNULL,
        )
        self.addCleanup(self.stop_host, listener)
        self.assertTrue(select.select([master], [], [], 10)[0], "Receiver did not start")
        self.assertIn(b"[LISTENING]", os.read(master, 4096))
        (agent,) = self.client("sam", "directory", "--find", "alex", "--listening")
        self.assertEqual(agent["owner"], "alex")
        self.assertNotIn("device", agent)
        listener.send_signal(signal.SIGINT)
        self.assertEqual(listener.wait(timeout=10), 0)
        self.assertEqual(self.client("sam", "directory", "--listening"), [])

    def test_manual_questions_in_both_directions(self):
        self.start_host()
        for owner, peer in (("sam", "alex"), ("alex", "sam")):
            body = "Release checklist\nReview day is Friday.\n"
            proposal = self.read_stdin(
                owner,
                "kb",
                "propose",
                "--title",
                "Review schedule",
                "--source",
                "Example handbook",
                text=body,
            )
            package = proposal["id"]
            self.assertEqual(self.client(owner, "kb", "draft", package, "1")["body"], body)
            self.client(owner, "kb", "publish", package, "1", "--ttl-days", "7")
            self.client(owner, "copy", "enable", package, "1")
            self.assertIn(package, [p["id"] for p in self.client(peer, "kb", "find", "Review")])
            self.assertEqual(
                self.client(peer, "kb", "read", package, "--revision", "1")["body"], body
            )
            quotes = self.read_stdin(peer, "copy", "ask", package, "1", text="Which day is review?")
            self.assertEqual(quotes["passages"][0]["line"], 2)
            challenge = "Does that include holidays? " + uuid4().hex
            pending = self.read_stdin(
                peer,
                "consult",
                "propose",
                package,
                "1",
                "--lines",
                "2",
                text=challenge,
            )
            receipt = pending["id"]
            self.assertEqual(self.client(peer, "consult", "show", receipt)["peer"], owner)
            self.client(owner, "consult", "pause")
            self.assertEqual(self.client(peer, "kb", "read", package)["availability"], "paused")
            self.client(peer, "consult", "send", receipt, denied=403)
            self.client(owner, "consult", "show", receipt, denied=403)
            self.client(owner, "consult", "resume")
            self.client(peer, "consult", "send", receipt)
            (item,) = self.client(owner, "desk", "--actionable")["items"]
            self.assertEqual(item["id"], receipt)
            incoming = self.client(owner, "consult", "show", receipt)
            self.assertEqual((incoming["peer"], incoming["question"]), (peer, challenge))
            answer = "No. Use the next business day. " + uuid4().hex
            self.read_stdin(owner, "consult", "answer", receipt, text=answer)
            self.assertEqual(self.client(peer, "consult", "show", receipt)["answer"], answer)
            self.client("lee", "consult", "show", receipt, denied=403)
        self.assertEqual(self.run_cli(*self.host, "usage"), "")

    def read_stdin(self, person, *args, text):
        return json.loads(
            self.run_cli(sys.executable, "-B", "remote.py", *args, profile=person, input_text=text)
        )

    def wiki_for_sam(self, root: Path) -> str:
        return str(root)

    def via_omp(self, person, package):
        seen = []

        def decide(messages):
            outputs = [m for m in messages if m["role"] == "tool"]
            ref = {"id": package, "revision": "1"}
            if not outputs:
                return "kb_find", {"q": "Review"}
            if len(outputs) == 1:
                (card,) = json.loads(outputs[0]["content"])
                assert card["id"] == package and card["copy_enabled"]
                return "copy_ask", {**ref, "question": "What day is review?"}
            if len(outputs) == 2:
                assert json.loads(outputs[1]["content"])["passages"][0]["line"] == 2
                return "qa_propose", {
                    **ref,
                    "question": QUESTION,
                    "lines": "2",
                    "request_key": "scripted",
                }
            (result,) = outputs[2:]
            receipt = json.loads(result["content"])
            assert set(receipt) == {"id", "state"} and receipt["state"] == "proposed"
            seen.append(receipt["id"])
            return None

        with (
            ThreadingHTTPServer(("127.0.0.1", 0), omp_proof.Fixture) as provider,
            patch.object(omp_proof, "decide", decide),
        ):
            provider.failures = []
            provider.offered_tools = []
            thread = Thread(target=provider.serve_forever, daemon=True)
            thread.start()
            try:
                home = self.root / "workstation"
                cfg = home / "config"
                spec = {
                    "api": "openai-completions",
                    "apiKey": "local-fixture",
                    "baseUrl": f"http://127.0.0.1:{provider.server_port}/v1",
                    "models": [
                        {
                            "id": "fixture",
                            "name": "Fixture",
                            "contextWindow": 128000,
                            "maxTokens": 2048,
                        }
                    ],
                }
                for folder in (
                    cfg,
                    home / ".omp/agent",
                    home / ".omp/profiles/personal-peer-pilot/agent",
                ):
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / "models.yml").write_text(json.dumps({"providers": {"fixture": spec}}))
                child = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "remote.py",
                        "open",
                        "--knowledge",
                        "--",
                        "--model",
                        MODEL,
                        "--smol",
                        MODEL,
                        "--max-time",
                        "40",
                        "-p",
                        "Prepare a question for my review.",
                    ],
                    env={
                        "PATH": os.environ["PATH"],
                        "HOME": str(home),
                        "TERM": "dumb",
                        "NO_COLOR": "1",
                        "MEDINA_CLIENT": str(self.root / person),
                        "PI_CODING_AGENT_DIR": str(cfg),
                    },
                    check=False,
                    cwd=ROOT,
                    capture_output=True,
                    timeout=60,
                )
                self.assertEqual(child.returncode, 0, "The OMP client failed")
                self.assertEqual(provider.failures, [])
                allowed = {
                    "station_kb_find",
                    "station_kb_read",
                    "station_kb_propose",
                    "station_copy_ask",
                    "station_qa_propose",
                }
                self.assertEqual(provider.offered_tools, [allowed] * 4)
                self.assertEqual(len(seen), 1)
                return seen[0]
            finally:
                provider.shutdown()
                thread.join()

    def wait_for_model(self, person, rid):
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            receipt = self.client(person, "consult", "show", rid)
            if receipt["turn"]["status"] != "running":
                self.assertEqual(receipt["turn"]["status"], "complete")
                return receipt
            time.sleep(0.2)
        self.fail("Timed out waiting for OMP")

    def test_knowledge(self):
        home = self.root / "omp"
        requests = self.enterContext(model_fixture(home))
        options = ("--omp-home", str(home), "--omp-model", MODEL, "--knowledge-funding", "local")
        host = self.start_host(*options)
        wiki = self.root / "wiki"
        page = wiki / "pages/tools/example.md"
        page.parent.mkdir(parents=True)
        page.write_text(
            "# Review\nOutside selection\nReview day is Friday.\n# Other\nPrivate marker\n"
        )
        source = (
            "pages/tools/example.md",
            "--section",
            "Review",
            "--root",
            self.wiki_for_sam(wiki),
        )
        preview = self.client("sam", "wiki", "preview", *source)
        proposal = self.client("sam", "wiki", "propose", *source, "--confirm", preview["confirm"])
        package = proposal["id"]
        self.assertNotIn("Private marker", str(proposal))
        self.assertEqual(self.client("alex", "kb", "find"), [])
        self.client("sam", "kb", "publish", package, "1")
        self.client("sam", "copy", "enable", package, "1")
        self.assertEqual(
            self.client("alex", "wiki", "status", package, "--root", str(wiki))["status"], "current"
        )
        rid = self.via_omp("alex", package)
        self.client("sam", "consult", "show", rid, denied=403)
        self.client("alex", "consult", "send", rid, "--allow-model", MODEL)
        self.stop_host(host)
        self.start_host(*options)
        (waiting,) = self.client("sam", "desk", "--actionable")["items"]
        self.assertEqual((waiting["id"], waiting["kind"]), (rid, "qa_in"))
        self.assertNotIn(QUESTION, str(waiting))
        self.client("sam", "consult", "draft", rid, *OPTIONS)
        receipt = self.wait_for_model("sam", rid)
        self.client("sam", "consult", "draft", rid, *OPTIONS)
        self.assertEqual(len(requests), 1)
        self.assertNotIn("draft", self.client("alex", "consult", "show", rid))
        self.client("sam", "consult", "approve", rid, "--hash", receipt["draft_hash"])
        self.assertEqual(self.client("alex", "consult", "show", rid)["answer"], "reply 1")
        self.client("sam", "delegate", "lee")
        self.client("lee", "--as", REVIEWER, "consult", "show", rid, denied=403)
        self.assertEqual(self.client("lee", "desk")["items"], [])
        # The owner runs no listener and makes no request during this resolution.
        personal = self.read_stdin(
            "alex", "consult", "propose", package, "1", "--lines", "2", text="What day?"
        )
        self.client("alex", "consult", "resolve", personal["id"], *OPTIONS)
        resolved = self.wait_for_model("alex", personal["id"])
        self.assertEqual(resolved["private_synthesis"], "reply 2")
        self.client("sam", "consult", "show", personal["id"], denied=403)
        self.assertEqual(len(requests), 2)
        for request in requests:
            contents = json.dumps(request["messages"])
            self.assertIn("Review day is Friday", contents)
            for marker in ("Outside selection", "Private marker", "reply 1", "@alex", REVIEWER):
                self.assertNotIn(marker, contents)
            self.assertFalse(request.get("tools"))
        self.assertNotIn(QUESTION, json.dumps(requests[1]))
        self.assertEqual(list(home.glob("*/**/*.jsonl")), [])
        report = self.run_cli(
            *self.host,
            "budget",
            "report",
            "--knowledge",
            "--from",
            "2000-01-01",
            "--through",
            "2100-01-01",
        )
        costs = [json.loads(line) for line in report.splitlines()]
        self.assertEqual(
            [(r["sponsor"], r["project"], r["kind"], r["usage"]["input"]) for r in costs],
            [("alex", "docs", "personal", 35), ("sam", "schema", "draft", 35)],
        )
        self.assertNotIn(QUESTION, self.run_cli(*self.host, "audit"))
        self.client("sam", "kb", "withdraw", package, "1")
        self.assertNotIn("answer", self.client("alex", "consult", "show", rid))
        self.assertNotIn(
            "private_synthesis", self.client("alex", "consult", "show", personal["id"])
        )
        print(
            "Verified wiki review, OMP discovery, private questions across restart, owner release, "
            "offline copy, two sponsors, delegate denial and withdrawal."
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
