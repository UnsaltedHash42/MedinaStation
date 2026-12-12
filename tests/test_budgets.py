"""Admission limits, audit and sponsor/project attribution across shared OMP sessions."""

import argparse
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from threading import Barrier
from unittest.mock import patch

from starlette.testclient import TestClient
from test_accounts import NamedProfiles
from test_sessions import Model

import budgets
from access import disable
from hosted import app
from usage import shared_usage


class MeasuredModel(Model):
    def knowledge_turn(self, prompt):
        return self("knowledge", prompt, None, None)

    def __call__(self, sid, prompt, previous, checkpoint):
        result = super().__call__(sid, prompt, previous, checkpoint)
        if prompt != "partial":
            result["usage"].update(cacheRead=1, cacheWrite=2)
        return result


class BudgetTests(NamedProfiles):
    def setUp(self):
        super().setUp()
        self.model = MeasuredModel()
        self.client = self.enterContext(
            TestClient(app(self.root, self.model, knowledge_funding="local"))
        )
        self.addCleanup(self.model.resume.set)
        self.parser = argparse.ArgumentParser()
        budgets.add_commands(self.parser.add_subparsers(dest="cmd"))
        self.one = self.call("alex", "session_new", title="private")
        self.two = self.call("alex", "session_new", title="also private")
        self.other = self.call("sam", "session_new", title="confidential")

    def command(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            budgets.run_command(self.station, self.parser.parse_args(["budget", *args]))
        rows = [json.loads(line) for line in output.getvalue().splitlines()]
        return rows if args[0] == "report" else rows[0]

    def submit(self, chat, person="alex", prompt="question", key="r1", expected=200):
        return self.call(
            person,
            "session_send",
            id=chat["id"],
            epoch=str(chat["epoch"]),
            request_key=key,
            prompt=prompt,
            expected=expected,
        )

    def finish(self, chat):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            row = self.call(chat["owner"], "session_show", id=chat["id"])
            if row["turns"][-1]["status"] != "running":
                return row
            time.sleep(0.02)
        self.fail("Turn did not finish")

    def test_guest_uses_own_allowance_and_original_project(self):
        self.command("set", "--person", "sam", "--turns", "1")
        self.command("set", "--project", "docs", "--turns", "1")
        offered = self.call("alex", "session_offer", id=self.one["id"], epoch="1", person="sam")
        taken = self.call("sam", "session_take", id=self.one["id"], epoch=str(offered["epoch"]))
        self.submit(taken, "sam")
        self.finish(taken)
        self.assertIn("Project", self.submit(self.two, expected=429)["error"])
        self.assertIn("Person", self.submit(self.other, "sam", expected=429)["error"])
        self.assertEqual(len(self.model.calls), 1)
        self.command("clear", "--project", "docs")
        self.submit(self.two)
        self.finish(self.two)
        (limit,) = self.command("status")["limits"]
        self.assertEqual((limit["scope"], limit["name"], limit["accepted"]), ("person", "sam", 1))

    def test_accepted_retries_and_reads_survive_pause(self):
        self.model.resume.clear()
        accepted = self.submit(self.one)
        self.assertTrue(self.model.started.wait(2))
        self.assertTrue(self.command("pause")["paused"])
        self.assertEqual(self.submit(self.one), accepted)
        self.submit(self.other, "sam", expected=429)
        self.assertEqual(self.call("sam", "session_show", id=self.other["id"]), self.other)
        self.model.resume.set()
        self.assertEqual(self.finish(self.one)["turns"][0]["status"], "complete")
        self.assertEqual(len(self.model.calls), 1)
        self.assertFalse(self.command("resume")["paused"])
        self.submit(self.other, "sam")
        self.finish(self.other)
        self.assertEqual(len(self.model.calls), 2)

    def test_race_across_sessions_accepts_only_one_turn(self):
        self.command("set", "--person", "alex", "--turns", "1")
        self.model.resume.clear()
        barrier = Barrier(2)

        def start(chat):
            barrier.wait(timeout=5)
            return self.client.post(
                "/v1/call",
                headers={"Authorization": "Bearer " + self.client_keys["alex"]},
                json={
                    "op": "session_send",
                    "args": {
                        "id": chat["id"],
                        "epoch": "1",
                        "request_key": "one",
                        "prompt": "hello",
                    },
                },
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(start, (self.one, self.two))), [200, 429])
        self.assertTrue(self.model.started.wait(2))
        self.assertEqual(len(self.model.calls), 1)
        (limit,) = self.command("status")["limits"]
        self.assertEqual((limit["accepted"], limit["running"]), (1, 1))
        self.assertIsNone(limit["measured_tokens"])

    def test_token_threshold_serializes_starts_and_stops_after_overrun(self):
        self.command("set", "--project", "docs", "--tokens", "8")
        self.model.resume.clear()
        self.submit(self.one)
        self.assertIn("waiting", self.submit(self.two, expected=429)["error"])
        self.model.resume.set()
        self.finish(self.one)
        self.assertIn("threshold", self.submit(self.two, expected=429)["error"])
        (limit,) = self.command("status")["limits"]
        self.assertEqual((limit["measured_tokens"], limit["incomplete"]), (10, 0))
        self.assertEqual(len(self.model.calls), 1)

    def test_guest_chat_and_private_draft_compete_for_one_sponsor_turn(self):
        self.command("set", "--person", "sam", "--turns", "1")
        self.model.resume.clear()
        sid = self.one["id"]
        self.call("alex", "session_offer", id=sid, epoch="1", person="sam")
        chat = self.call("sam", "session_take", id=sid, epoch="2")
        package = self.call(
            "sam", "kb_propose", title="Schedule", body="Friday", source="Guide", base="0"
        )
        ref = {"id": package["id"], "revision": "1"}
        self.call("sam", "kb_publish", **ref)
        receipt = self.call("alex", "qa_propose", **ref, question="Which day?", request_key="q")
        self.call("alex", "qa_send", id=receipt["id"], allow_model=self.model.model)
        requests = {
            "session_send": {
                "id": sid,
                "epoch": str(chat["epoch"]),
                "request_key": "a",
                "prompt": "Hello",
            },
            "qa_draft": {"id": receipt["id"], "model": self.model.model, "funding": "local"},
        }
        barrier = Barrier(2)

        def start(op):
            barrier.wait(timeout=5)
            return self.client.post(
                "/v1/call",
                headers={"Authorization": "Bearer " + self.client_keys["sam"]},
                json={"op": op, "args": requests[op]},
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = dict(zip(requests, pool.map(start, requests), strict=True))
        self.assertEqual(sorted(results.values()), [200, 429])
        self.assertTrue(self.model.started.wait(2))
        self.assertEqual(len(self.model.calls), 1)
        (row,) = self.command("report", "--from", "2000-01-01", "--through", "2100-01-01")
        project = "docs" if results["session_send"] == 200 else "schema"
        self.assertEqual((row["sponsor"], row["project"], row["running"]), ("sam", project, 1))

    def test_partial_and_uncertain_turns_block_token_policy_and_count_toward_turns(self):
        self.submit(self.one, prompt="partial")
        self.finish(self.one)
        self.command("set", "--person", "alex", "--tokens", "100")
        self.assertIn("incomplete", self.submit(self.two, expected=429)["error"])
        self.command("set", "--person", "alex", "--turns", "2")
        self.submit(self.two, prompt="fail")
        self.assertEqual(self.finish(self.two)["turns"][0]["status"], "uncertain")
        third = self.call("alex", "session_new", title="Another chat")
        self.assertIn("turn limit", self.submit(third, expected=429)["error"])
        self.command("set", "--person", "alex", "--tokens", "100")
        self.assertIn("incomplete", self.submit(third, expected=429)["error"])
        (limit,) = self.command("status")["limits"]
        self.assertEqual((limit["incomplete"], limit["accepted"]), (2, 2))

    def test_report_dates_projects_and_utc_reset(self):
        self.station.register("design/alex/editor", "Editor")
        second_project = self.call(
            "alex", "session_new", address="design/alex/editor", title="draft"
        )
        self.command("set", "--person", "alex", "--turns", "1")
        for chat, stamp in [
            (self.one, "2024-01-01 00:00:00"),
            (second_project, "2024-01-02 23:59:59"),
        ]:
            self.submit(chat)
            self.finish(chat)
            self.station.db.execute(
                "UPDATE shared_turns SET created_at=? WHERE session_id=?", (stamp, chat["id"])
            )
        self.submit(self.two)
        self.finish(self.two)
        disable(self.station, "alex")
        report = self.command("report", "--from", "2024-01-01", "--through", "2024-01-02")
        self.assertEqual(
            [(r["sponsor"], r["project"], r["model"], r["complete"]) for r in report],
            [("alex", "design", "fixture/chat", 1), ("alex", "docs", "fixture/chat", 1)],
        )
        self.assertNotIn("question", json.dumps(report))
        self.assertEqual(shared_usage(self.station)[0]["complete"], 3)
        self.assertEqual(
            self.command("report", "--from", "2024-01-03", "--through", "2024-01-03"), []
        )
        with self.assertRaises(ValueError):
            self.command("report", "--from", "2024-01-02", "--through", "2024-01-01")

    def test_validation_and_atomic_audit(self):
        for option in [(), ("--tokens", "-1"), ("--turns", str(2**63))]:
            with self.assertRaises(ValueError):
                self.command("set", "--person", "alex", *option)
        with self.assertRaises(ValueError):
            self.command("set", "--project", "missing", "--turns", "1")
        with (
            patch.object(self.station, "record", side_effect=RuntimeError("audit write failed")),
            self.assertRaises(RuntimeError),
        ):
            self.command("pause")
        self.assertFalse(self.command("status")["paused"])
        self.command("set", "--person", "alex", "--turns", "0")
        self.submit(self.one, expected=429)
        self.command("clear", "--person", "alex")
        events = self.station.db.execute(
            "SELECT action,subject FROM events WHERE action LIKE 'budget_%' ORDER BY seq"
        ).fetchall()
        self.assertEqual([r["action"] for r in events], ["budget_set", "budget_clear"])
        self.assertEqual(json.loads(events[0]["subject"])["turns"], 0)
        self.assertEqual(self.model.calls, [])
