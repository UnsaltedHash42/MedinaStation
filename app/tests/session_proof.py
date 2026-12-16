"""Hand a hosted OMP conversation between named HTTPS profiles on one machine."""

import json
import unittest
from uuid import uuid4

from https_proof import WRITER, HostedProfiles
from test_shared_omp import MODEL, model_fixture


class SessionHandoff(HostedProfiles):
    def test_handoff(self) -> None:
        home = self.root / "omp"
        requests = self.enterContext(model_fixture(home))
        options = ("--omp-home", str(home), "--omp-model", MODEL)
        self.enroll("sam-tablet", "sam")
        first = self.start_host(*options)

        created = self.client("alex", "session", "new", "Release notes")
        sid = created["id"]
        self.assertEqual((created["owner"], created["address"]), ("alex", WRITER))
        self.assertTrue(created["is_controller"])
        prompt = "Record release " + uuid4().hex
        sent = self.client("alex", "session", "send", sid, prompt, "--key", uuid4().hex)
        omp_id = sent["omp_id"]
        self.assertTrue(omp_id)
        self.assertEqual(sent["turns"][0]["answer"], "reply 1")

        # Mailbox access alone must never disclose a hosted conversation.
        self.client("alex", "delegate", "lee")
        as_writer = ("--as", WRITER)
        self.assertEqual(self.client("lee", *as_writer, "whoami")["access"], "delegate")
        self.assertEqual(self.client("lee", "session", "list"), [])
        self.client("lee", *as_writer, "session", "show", sid, denied=403)
        self.client("lee", "session", "take", sid, denied=403)

        offered = self.client("alex", "session", "offer", sid, "sam")
        self.assertEqual(offered["offered_to"], "sam")
        self.stop_host(first)
        self.start_host(*options)

        self.assertEqual([s["id"] for s in self.client("sam", "session", "list")], [sid])
        self.client("sam", "session", "send", sid, "Before takeover", denied=403)
        taken = self.client("sam", "session", "take", sid)
        self.assertTrue(taken["is_controller"])
        self.assertEqual((taken["controller"], taken["omp_id"]), ("sam", omp_id))
        self.assertEqual(taken["turns"], sent["turns"])
        self.client("alex", "session", "send", sid, "Stale writer", denied=403)
        self.assertFalse(self.client("sam-tablet", "session", "show", sid)["is_controller"])
        self.client("sam-tablet", "session", "send", sid, "Other device", denied=403)

        follow_up = "What release did Alex record?"
        submit = ("session", "send", sid, follow_up, "--key", uuid4().hex)
        resumed = self.client("sam", *submit)
        self.assertEqual(resumed["omp_id"], omp_id)
        self.assertEqual(self.client("sam", *submit)["turns"], resumed["turns"])
        self.assertEqual(len(requests), 2)
        revoked = self.client("alex", "session", "revoke", sid, "sam")
        self.assertIsNone(revoked["controller"])
        self.client("sam", "session", "show", sid, denied=403)
        self.client("sam", "session", "take", sid, denied=403)
        recovered = self.client("alex", "session", "take", sid)
        self.assertTrue(recovered["is_controller"])
        self.assertEqual((recovered["controller"], recovered["omp_id"]), ("alex", omp_id))
        final = self.client("alex", "session", "send", sid, "Finish", "--key", uuid4().hex)
        self.assertEqual(final["omp_id"], omp_id)
        self.assertEqual(len(requests), 3)
        self.assertEqual(
            [(t["sponsor"], t["prompt"], t["answer"]) for t in final["turns"]],
            [
                ("alex", prompt, "reply 1"),
                ("sam", follow_up, "reply 2"),
                ("alex", "Finish", "reply 3"),
            ],
        )
        history = []
        for request, turn in zip(requests, final["turns"], strict=True):
            self.assertEqual((turn["status"], turn["model"]), ("complete", MODEL))
            self.assertEqual(
                turn["usage"], {"input": 35, "output": 3, "cacheRead": 0, "cacheWrite": 0}
            )

            # Check the context sent to the model independently of the server's transcript.
            history.append(("user", turn["prompt"]))
            context = []
            for message in request["messages"]:
                if message["role"] == "system":
                    continue
                content = message["content"]
                if message["role"] == "user":
                    # OMP can prepend a system reminder to the user's JSON-quoted text.
                    content = json.loads(content[-1]["text"])
                context.append((message["role"], content))
            self.assertEqual(context, history)
            history.append(("assistant", turn["answer"]))

        detached = self.client("alex", "session", "detach", sid)
        self.assertIsNone(detached["controller"])
        self.client("alex", "session", "send", sid, "After detach", denied=403)
        audit = self.run_cli(*self.host, "audit")
        self.assertNotIn(prompt, audit)
        self.assertNotIn("reply 1", audit)
        events = [json.loads(line) for line in audit.splitlines()]
        self.assertEqual(
            [
                (e["action"], e["actor"], e["request_id"])
                for e in events
                if e["session"] == sid and e["action"].startswith("session_turn_")
            ],
            [
                (action, turn["sponsor"], turn["id"])
                for turn in final["turns"]
                for action in ("session_turn_started", "session_turn_complete")
            ],
        )
        totals = [json.loads(line) for line in self.run_cli(*self.host, "usage").splitlines()]
        self.assertEqual(
            [
                (r["sponsor"], r["complete"], r["usage"]["input"], r["usage"]["output"])
                for r in totals
            ],
            [("alex", 2, 70, 6), ("sam", 1, 35, 3)],
        )
        print(f"Verified shared conversation {sid} and OMP session {omp_id} across host restart")
        print(
            "Verified three scripted turns, matching audit entries for alex, sam, alex and one deduplicated retry"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
