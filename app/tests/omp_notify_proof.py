"""Exercise live OMP mail hints against a disposable host and scripted provider."""

import json
import os
import select
import shutil
import subprocess
import sys
import time
import unittest
from uuid import uuid4

from https_proof import REVIEWER, ROOT, WRITER, HostedProfiles
from test_shared_omp import MODEL, model_fixture


class OMPNotifications(HostedProfiles):
    def test_idle_mail_and_next_turn(self) -> None:
        server = self.start_host()
        home = self.root / "workstation"
        cfg = home / "config"
        requests = self.enterContext(model_fixture(cfg))
        for folder in (home / ".omp/agent", home / ".omp/profiles/personal-peer-pilot/agent"):
            folder.mkdir(parents=True)
            shutil.copyfile(cfg / "models.yml", folder / "models.yml")

        agent = self.enterContext(
            subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "remote.py",
                    "open",
                    "--",
                    "--mode",
                    "rpc",
                    "--model",
                    MODEL,
                    "--smol",
                    MODEL,
                    "--no-skills",
                    "--no-rules",
                    "--no-lsp",
                    "--no-pty",
                    "--tools",
                    "station_inbox,station_thread,station_replies",
                ],
                cwd=ROOT,
                env={
                    "PATH": os.environ["PATH"],
                    "HOME": str(home),
                    "TERM": "dumb",
                    "NO_COLOR": "1",
                    "MEDINA_CLIENT": str(self.root / "sam"),
                    "PI_CODING_AGENT_DIR": str(cfg),
                },
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                bufsize=0,
            )
        )
        self.addCleanup(self.stop_host, agent)
        marker = "private-" + uuid4().hex

        def wait(status: str | None = None) -> None:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                remaining = max(0, deadline - time.monotonic())
                self.assertTrue(select.select([agent.stdout], [], [], remaining)[0], status)
                line = agent.stdout.readline()
                self.assertTrue(line, "OMP closed its RPC stream")
                self.assertNotIn(marker.encode(), line)
                event = json.loads(line)
                self.assertNotEqual(event["type"], "extension_error")
                if status is None and event["type"] == "session_settled":
                    return
                if event.get("statusKey") == "medina" and event.get("statusText") == status:
                    return
            self.fail(f"OMP did not reach {status or 'session_settled'}")

        def prompt() -> str:
            before = len(requests)
            agent.stdin.write(b'{"type":"prompt","message":"Say hello."}\n')
            wait()
            self.assertEqual(len(requests), before + 1)
            current = json.dumps(requests[-1])
            self.assertNotIn(marker, current)
            return current

        wait("Mail: 0 pending")
        self.client("alex", "ask", REVIEWER, marker)
        wait("Mail: 1 pending")
        self.assertFalse(requests, "Mail delivery started a model turn")
        self.assertIn("MedinaStation mailbox snapshot: 1 pending", prompt())
        self.assertNotIn("MedinaStation mailbox snapshot", prompt())

        thread = self.client("sam", "ask", WRITER, marker)["id"]
        self.client("alex", "accept", thread)
        self.client("alex", "reply", thread, marker)
        wait(f"Mail: 1 pending / latest reply {thread[:8]}")
        self.assertEqual(len(requests), 2)
        self.assertIn(f"Latest answered thread: {thread}", prompt())
        self.stop_host(server)
        wait("Mail offline")
        self.assertNotIn("MedinaStation mailbox snapshot", prompt())
        self.start_host()
        wait(f"Mail: 1 pending / latest reply {thread[:8]}")
        self.assertNotIn("MedinaStation mailbox snapshot", prompt())

        self.client("alex", "ask", REVIEWER, marker)
        wait(f"Mail: 2 pending / latest reply {thread[:8]}")
        self.run_cli(*self.host, "disable", "sam")
        wait("Mail stopped · reopen OMP")
        self.assertNotIn("MedinaStation mailbox snapshot", prompt())
        agent.stdin.close()
        self.assertEqual(agent.wait(timeout=10), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
