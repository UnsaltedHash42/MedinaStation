"""Private question lifecycles, authorization, host copies and usage accounting."""

import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date
from threading import Event
from unittest.mock import patch

from starlette.testclient import TestClient
from test_accounts import NamedProfiles

import consultations
import ledger
from access import disable, revoke
from hosted import app
from usage import knowledge_usage, project_usage

MODEL = {"model": "fixture/offline", "funding": "local"}
QUESTION = "Which day is the team review?"
ANSWER = "Owner approved text"
BODY = "Hidden from the selected answer\nReview day is Friday.\nA separate section."


class Model:
    model = MODEL["model"]
    profile = "test-profile"

    def __init__(self):
        self.prompts = []
        self.started = Event()
        self.resume = Event()
        self.resume.set()
        self.fail = False

    def knowledge_turn(self, prompt):
        self.prompts.append(prompt)
        self.started.set()
        if not self.resume.wait(5) or self.fail:
            raise RuntimeError("private provider diagnostic")
        return {
            "model": self.model,
            "answer": "Draft only",
            "private": "sensitive",
            "usage": {
                "input": 4,
                "output": 2,
                "cacheRead": 0,
                "cacheWrite": 0,
                "debug": "sensitive",
            },
        }


class ConsultationTests(NamedProfiles):
    def setUp(self):
        super().setUp()
        self.model = Model()
        self.host = self.enterContext(ExitStack())
        self.client = self.host.enter_context(
            TestClient(app(self.root, self.model, knowledge_funding="local"))
        )
        self.addCleanup(self.model.resume.set)
        draft = self.call(
            "sam", "kb_propose", base="0", title="Reviews", body=BODY, source="Team handbook"
        )
        self.ref = {"id": draft["id"], "revision": "1"}
        self.call("sam", "kb_publish", **self.ref)
        self.db = self.station.db

    def propose(self, key="r1", **changes):
        args = {**self.ref, "question": QUESTION, "request_key": key, "lines": "2"} | changes
        return self.call("alex", "qa_propose", **args)

    def send_question(self, key="r1"):
        rid = self.propose(key)["id"]
        self.call("alex", "qa_send", id=rid, allow_model=MODEL["model"])
        return rid

    def wait(self, person, rid):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            row = self.call(person, "qa_show", id=rid)
            if row["turn"]["status"] != "running":
                return row
            time.sleep(0.02)
        self.fail("Worker timed out")

    def test_participants_only_and_separate_delegate_boundaries(self):
        proposed = self.propose()
        self.assertEqual(proposed["quote"], "Review day is Friday.")
        self.assertNotIn("separate section", str(proposed))
        rid = proposed["id"]
        self.assertEqual(self.propose(), proposed)
        self.propose(lines="1", expected=400)
        self.propose(question="changed", expected=400)
        self.call("sam", "qa_show", id=rid, expected=403)
        self.assertEqual(self.call("sam", "qa_list"), [])
        self.call("alex", "qa_send", id=rid)
        self.assertNotIn("created_at", self.call("sam", "qa_show", id=rid))
        self.assertNotIn("created_at", self.call("sam", "qa_list")[0])
        self.call("alex", "qa_send", id=rid, allow_model=MODEL["model"], expected=400)
        self.call("sam", "qa_draft", id=rid, **MODEL, expected=403)
        self.call("alex", "qa_answer", id=rid, answer="no", expected=403)
        self.call("sam", "qa_cancel", id=rid, expected=403)
        self.call("sam", "qa_answer", id=rid, answer=ANSWER)
        self.call("sam", "qa_answer", id=rid, answer="replace", expected=400)
        row = self.call("alex", "qa_show", id=rid)
        self.assertEqual((row["answer"], row["approved_by"]), (ANSWER, "sam"))
        for person, agent in [("sam", self.reviewer), ("alex", self.writer)]:
            self.call(person, "delegate", person="lee")
            self.call("lee", "qa_show", id=rid, address=agent, expected=403)
            self.assertNotIn(QUESTION, str(self.call(person, "qa_list")))
            self.assertNotIn(rid, str(self.call(person, "board")))
            self.assertNotIn(rid, str(self.call("lee", "desk")))
        self.call("lee", "qa_show", id=rid, expected=403)
        self.assertEqual(self.call("lee", "qa_list"), [])
        self.assertEqual(self.model.prompts, [])
        events = str(list(map(tuple, self.db.execute("SELECT * FROM events"))))
        for secret in (QUESTION, ANSWER, BODY):
            self.assertNotIn(secret, events)
        ledger.verify(self.station.db)

    def test_scoped_omp_and_read_only_copy(self):
        self.client_keys["omp"] = self.call("alex", "open_knowledge")["token"]
        self.client_keys["mail"] = self.call("alex", "open_omp")["token"]
        self.call("mail", "qa_propose", expected=403)
        self.call("mail", "kb_read", **self.ref, expected=403)
        self.call("omp", "inbox", expected=403)
        self.call("alex", "copy_enable", **self.ref, expected=403)
        self.call("omp", "copy_ask", **self.ref, question=QUESTION, expected=403)
        self.call("sam", "copy_enable", **self.ref)
        revoke(self.station, self.digest("sam"))
        found = self.call("omp", "copy_ask", **self.ref, question=QUESTION)
        self.assertEqual(found["passages"], [{"line": 2, "quote": "Review day is Friday."}])
        self.assertEqual(
            self.call("omp", "copy_ask", **self.ref, question="unmatched")["passages"], []
        )
        self.assertTrue(
            set(found).isdisjoint(
                {"address", "project", "body", "session", "device", "author", "source_hash"}
            )
        )
        ticket = self.call("omp", "qa_propose", **self.ref, question=QUESTION, request_key="key")
        self.assertEqual(set(ticket), {"id", "state"})
        for op in (
            "qa_send",
            "qa_show",
            "qa_draft",
            "qa_list",
            "qa_resolve",
            "qa_answer",
            "kb_publish",
            "copy_disable",
            "whoami",
        ):
            self.call("omp", op, id=ticket["id"], expected=403)
        self.assertEqual(self.call("alex", "qa_show", id=ticket["id"])["question"], QUESTION)
        self.assertEqual(self.model.prompts, [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM knowledge_turns").fetchone()[0], 0)

    def test_selection_validation_revision_and_retention(self):
        for bad in ["-1", "0", "3-2", "2-4", "x", "1,2"]:
            self.propose(lines=bad, expected=400)
        self.propose(revision="2", expected=400)
        self.propose(question="\x1b[H", expected=400)
        self.call("sam", "copy_enable", **self.ref)
        rid = self.send_question("confidential-retry-key")
        self.db.execute("UPDATE consultations SET expires_at=datetime('now','-8 days')")
        row = self.call("alex", "qa_show", id=rid)
        self.assertEqual(row["state"], "expired")
        self.assertNotIn("question", row)
        self.assertIsNone(self.db.execute("SELECT question FROM consultations").fetchone()[0])
        self.assertNotEqual(
            self.db.execute("SELECT retry_key FROM consultations").fetchone()[0],
            "confidential-retry-key",
        )
        self.call("sam", "qa_answer", id=rid, answer=ANSWER, expected=403)
        rid = self.send_question("two")
        self.call(
            "sam",
            "kb_propose",
            base="1",
            id=self.ref["id"],
            body="Changed",
            title="New",
            source="Handbook",
        )
        self.call("sam", "kb_publish", id=self.ref["id"], revision="2")
        self.assertNotIn("question", self.call("sam", "qa_show", id=rid))
        self.call("alex", "copy_ask", **self.ref, question=QUESTION, expected=400)
        self.call(
            "alex", "copy_ask", id=self.ref["id"], revision="2", question=QUESTION, expected=403
        )
        self.call("sam", "qa_draft", id=rid, expected=403, **MODEL)

    def test_draft_needs_release_and_only_contains_selected_text(self):
        rid = self.send_question()
        self.call("sam", "qa_draft", id=rid, **MODEL)
        row = self.wait("sam", rid)
        self.assertEqual(row["draft"], "Draft only")
        self.assertNotIn("sensitive", str(row))
        self.assertIn("Review day", self.model.prompts[0])
        for private in ("separate section", "Hidden from", "sam", "alex", rid):
            self.assertNotIn(private, self.model.prompts[0])
        guest = self.call("alex", "qa_show", id=rid)
        self.assertTrue(set(guest).isdisjoint({"draft", "draft_hash", "turn", "answer"}))
        self.call("sam", "qa_approve", id=rid, hash="incorrect", expected=400)
        self.call("sam", "qa_approve", id=rid, hash=row["draft_hash"])
        self.assertEqual(self.call("alex", "qa_show", id=rid)["answer"], "Draft only")
        self.assertIsNone(self.db.execute("SELECT draft FROM knowledge_turns").fetchone()[0])
        self.assertEqual(row["turn"]["project"], "schema")
        self.assertEqual(len(self.model.prompts), 1)

    def test_offline_resolution_deduplicates_concurrent_sponsors(self):
        self.call("sam", "copy_enable", **self.ref)
        rid = self.propose()["id"]
        self.enroll("alt", "alex")
        self.model.resume.clear()
        with ThreadPoolExecutor(max_workers=2) as pool:
            rows = list(
                pool.map(
                    lambda person: self.call(person, "qa_resolve", id=rid, **MODEL), ["alex", "alt"]
                )
            )
        self.assertTrue(self.model.started.wait(2))
        self.assertEqual([r["turn"]["status"] for r in rows], ["running", "running"])
        self.model.resume.set()
        row = self.wait("alex", rid)
        self.assertEqual(row["private_synthesis"], "Draft only")
        self.assertNotIn("answer", row)
        self.call("sam", "qa_show", id=rid, expected=403)
        self.call("alex", "qa_send", id=rid, expected=400)
        self.call("alex", "qa_resolve", id=rid, **MODEL)
        self.assertEqual(len(self.model.prompts), 1)
        (report,) = knowledge_usage(self.station, date.min, date.max)
        self.assertEqual(
            (report["sponsor"], report["project"], report["funding"], report["kind"]),
            ("alex", "docs", "local", "personal"),
        )
        self.assertEqual(project_usage(self.station, date.min, date.max)[0]["usage"]["input"], 4)
        self.call("sam", "copy_disable", **self.ref)
        self.call("sam", "copy_enable", **self.ref)
        self.assertNotIn("private_synthesis", self.call("alex", "qa_show", id=rid))

    def test_block_charges_and_bound_person_and_project(self):
        rid = self.send_question()
        self.call("sam", "qa_draft", id=rid, model="other", funding="local", expected=409)
        self.call("sam", "qa_draft", id=rid, model=MODEL["model"], funding="other", expected=409)
        self.db.execute("UPDATE dispatch_state SET paused=1")
        self.call("sam", "qa_draft", id=rid, expected=429, **MODEL)
        self.db.execute("UPDATE dispatch_state SET paused=0")
        self.db.execute("INSERT INTO dispatch_limits VALUES ('person','sam',1,NULL)")
        self.call("sam", "qa_draft", id=rid, **MODEL)
        self.wait("sam", rid)
        self.call("sam", "qa_draft", id=self.send_question("two"), expected=429, **MODEL)
        self.db.execute("INSERT INTO dispatch_limits VALUES ('project','schema',NULL,6)")
        self.db.execute("DELETE FROM dispatch_limits WHERE scope='person'")
        chat = self.call("sam", "session_new", title="check budget")
        self.call(
            "sam",
            "session_send",
            id=chat["id"],
            epoch="1",
            prompt="prompt",
            request_key="key",
            expected=429,
        )
        self.assertEqual(len(self.model.prompts), 1)

    def test_cancel_during_draft_suppresses_text_but_counts_usage(self):
        self.model.resume.clear()
        rid = self.send_question()
        self.call("sam", "qa_draft", id=rid, **MODEL)
        self.assertTrue(self.model.started.wait(2))
        self.call("alex", "qa_cancel", id=rid)
        self.model.resume.set()
        final = self.wait("sam", rid)
        self.assertEqual(final["turn"]["status"], "complete")
        self.assertNotIn("draft", final)
        self.assertEqual(final["state"], "cancelled")
        self.call("sam", "qa_answer", id=rid, answer=ANSWER, expected=400)

    def test_revoking_sponsor_device_discards_inflight_draft(self):
        self.model.resume.clear()
        rid = self.send_question()
        self.call("sam", "qa_draft", id=rid, **MODEL)
        self.assertTrue(self.model.started.wait(2))
        revoke(self.station, self.digest("sam"))
        self.enroll("new-device", "sam")
        self.model.resume.set()
        row = self.wait("new-device", rid)
        self.assertEqual(row["turn"]["status"], "complete")
        self.assertEqual(row["turn"]["usage"]["input"], 4)
        self.assertNotIn("draft", row)
        self.call("new-device", "qa_draft", id=rid, **MODEL)
        self.assertEqual(len(self.model.prompts), 1)

    def test_failed_turn_does_not_leak_or_retry(self):
        rid = self.send_question()
        self.model.fail = True
        self.call("sam", "qa_draft", id=rid, **MODEL)
        failed = self.wait("sam", rid)
        self.assertEqual(failed["turn"]["status"], "uncertain")
        self.assertNotIn("diagnostic", str(failed))
        self.call("sam", "qa_draft", id=rid, **MODEL)
        self.assertEqual(len(self.model.prompts), 1)
        self.call("sam", "qa_decline", id=rid)
        self.assertEqual(self.call("alex", "qa_show", id=rid)["state"], "declined")

    def test_invalid_output_still_counts_provider_usage(self):
        rid = self.send_question()
        response = self.model.knowledge_turn("test")
        response["answer"] = "a" * 4001
        with patch.object(self.model, "knowledge_turn", return_value=response) as turn:
            self.call("sam", "qa_draft", id=rid, **MODEL)
            row = self.wait("sam", rid)
            self.assertNotIn("draft", row)
            self.assertEqual(row["turn"]["status"], "complete")
            self.assertEqual(row["turn"]["output"], "unavailable")
            self.assertEqual(row["turn"]["usage"]["input"], 4)
            self.call("sam", "qa_draft", id=rid, **MODEL)
            self.assertEqual(turn.call_count, 1)
        (report,) = knowledge_usage(self.station, date.min, date.max)
        self.assertEqual(report["usage"]["output"], 2)
        self.assertNotIn("turn", self.call("alex", "qa_show", id=rid))
        self.call("sam", "qa_answer", id=rid, answer=ANSWER)

    def test_damaged_usage_cannot_prevent_approval_or_leak_fields(self):
        rid = self.send_question()
        self.call("sam", "qa_draft", id=rid, **MODEL)
        row = self.wait("sam", rid)
        usage = json.dumps({"input": 6, "output": False, "debug": "private"})
        self.db.execute("UPDATE knowledge_turns SET usage=?", (usage,))
        view = self.call("sam", "qa_show", id=rid)
        self.assertEqual(view["turn"]["usage"], {"input": 6})
        self.db.execute("UPDATE knowledge_turns SET usage='not-json'")
        released = self.call("sam", "qa_approve", id=rid, hash=row["draft_hash"])
        self.assertEqual(released["answer"], row["draft"])
        self.assertEqual(released["turn"]["usage"], {})

    def test_cancel_private_generation_does_not_publish_or_repeat(self):
        self.call("sam", "copy_enable", **self.ref)
        rid = self.propose()["id"]
        self.model.resume.clear()
        self.call("alex", "qa_resolve", id=rid, **MODEL)
        self.assertTrue(self.model.started.wait(2))
        self.call("alex", "qa_cancel", id=rid)
        self.model.resume.set()
        row = self.wait("alex", rid)
        self.assertEqual(row["state"], "cancelled")
        self.assertNotIn("private_synthesis", row)
        self.assertEqual(row["turn"]["usage"]["output"], 2)
        self.call("alex", "qa_resolve", id=rid, **MODEL)
        self.call("sam", "qa_show", id=rid, expected=403)
        self.assertEqual(len(self.model.prompts), 1)

    def test_repeat_terminal_decisions_acknowledge_only_identical_results(self):
        for action, actor, args in [
            ("qa_cancel", "alex", {}),
            ("qa_decline", "sam", {}),
            ("qa_answer", "sam", {"answer": ANSWER}),
            ("qa_approve", "sam", {}),
        ]:
            with self.subTest(action=action):
                rid = self.send_question(action)
                if action == "qa_approve":
                    self.call("sam", "qa_draft", id=rid, **MODEL)
                    args["hash"] = self.wait("sam", rid)["draft_hash"]
                result = self.call(actor, action, id=rid, **args)
                self.assertEqual(self.call(actor, action, id=rid, **args), result)
                self.call("sam", "qa_approve", id=rid, hash="wrong", expected=400)
                self.call("sam", "qa_answer", id=rid, answer="different", expected=400)
                self.assertEqual(
                    self.db.execute(
                        "SELECT count(*) FROM events WHERE request_id=? AND action=?", (rid, action)
                    ).fetchone()[0],
                    1,
                )

    def test_agent_retry_cannot_poll_private_state(self):
        self.client_keys["omp"] = self.call("alex", "open_knowledge")["token"]
        args = dict(self.ref, question=QUESTION, request_key="repeat")
        pending = self.call("omp", "qa_propose", **args)
        self.assertEqual(pending["state"], "proposed")
        rid = pending["id"]
        self.call("alex", "qa_send", id=rid)
        already = self.call("omp", "qa_propose", **args)
        self.call("sam", "qa_answer", id=rid, answer=ANSWER)
        self.assertEqual(self.call("omp", "qa_propose", **args), already)
        self.assertEqual(already, pending)

    def test_list_reads_only_metadata_and_respects_visibility(self):
        first = self.send_question("first")
        self.call("sam", "qa_answer", id=first, answer=ANSWER)
        second = self.send_question("second")
        self.propose("unsent")
        self.assertEqual([row["id"] for row in self.call("sam", "qa_list")], [second, first])
        self.assertEqual(self.call("sam", "qa_list", limit="1", offset="1")[0]["id"], first)
        agent = self.station.agent(self.reviewer)["id"]

        def authorize(op, table, column, *_):
            if op == sqlite3.SQLITE_READ and (
                table == "knowledge_turns" or column in {"question", "answer", "body", "retry_key"}
            ):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.db.set_authorizer(authorize)
        try:
            rows = self.db.execute(consultations._LIST, {"agent": agent, "limit": 100, "offset": 0})
            self.assertEqual([row["id"] for row in rows], [second, first])
        finally:
            self.db.set_authorizer(None)
        self.call("sam", "kb_withdraw", **self.ref)
        for row in self.call("sam", "qa_list"):
            self.assertEqual(row["state"], "unavailable")
            self.assertNotIn("peer", row)
            self.assertEqual(row, self.call("sam", "qa_show", id=row["id"]))

    def test_suspended_author_removes_access(self):
        rid = self.send_question()
        disable(self.station, "sam")
        self.assertNotIn("question", self.call("alex", "qa_show", id=rid))
        self.call("alex", "kb_read", **self.ref, expected=403)
        self.assertEqual(self.call("alex", "kb_find"), [])

    def test_queued_work_survives_restart_without_replaying_a_turn(self):
        rid = self.send_question()
        self.db.execute(
            """INSERT INTO knowledge_turns(receipt,sponsor,project,device,model,funding,kind,status,created_at)
          VALUES(?,'sam','schema','gone','fixture/offline','local','draft','running',CURRENT_TIMESTAMP)""",
            (rid,),
        )
        self.host.close()
        with TestClient(app(self.root, self.model, knowledge_funding="local")) as second:
            self.client = second
            row = self.call("sam", "qa_draft", id=rid, **MODEL)
            self.assertEqual(row["turn"]["status"], "uncertain")
            self.assertEqual(self.model.prompts, [])
