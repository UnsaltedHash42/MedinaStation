"""Shared conversations under concurrent turns, device changes and interrupted writes."""

import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import patch
from uuid import uuid4

from starlette.testclient import TestClient
from test_accounts import NamedProfiles

from access import disable, revoke
from hosted import app, grant
from shared_sessions import SharedSessions


class Model:
    model = "fixture/chat"
    profile = "fixture-settings"

    def __init__(self):
        self.calls = []
        self.started = Event()
        self.resume = Event()
        self.resume.set()

    def __call__(self, sid, prompt, previous, checkpoint):
        self.calls.append((sid, prompt, previous, checkpoint))
        self.started.set()
        if not self.resume.wait(timeout=10):
            raise TimeoutError
        if prompt == "fail":
            raise RuntimeError("sensitive provider diagnostics")
        return {
            "answer": "Received",
            "model": self.model,
            "omp_id": previous or str(uuid4()),
            "usage": {"input": 5, "output": 2},
            "checkpoint": "checkpoint-" + str(len(self.calls)),
        }


class SharedTests(NamedProfiles):
    def setUp(self):
        super().setUp()
        self.disabled = self.client
        self.model = Model()
        self.client = self.enterContext(TestClient(app(self.root, self.model)))
        self.addCleanup(self.model.resume.set)
        self.chat = self.call("alex", "session_new", title="Shared doc")

    def do(self, device, op, chat=None, **kwargs):
        chat = chat or self.chat
        return self.call(device, "session_" + op, id=chat["id"], epoch=str(chat["epoch"]), **kwargs)

    def submit(self, person="alex", chat=None, prompt="A", retry="first", **kwargs):
        return self.do(person, "send", chat, request_key=retry, prompt=prompt, **kwargs)

    def finished(self, chat=None, status="complete"):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            current = self.do("alex", "show", chat)
            if current["turns"][-1]["status"] != "running":
                self.assertEqual(current["turns"][-1]["status"], status)
                return current
            time.sleep(0.02)
        self.fail("Turn never finished")

    def test_explicit_opt_in_and_credential_boundaries(self):
        with patch.object(self, "client", self.disabled):
            self.call("alex", "session_new", title="Disabled", expected=409)
            self.submit(expected=409)
            self.do("alex", "show")
        self.client_keys["old"] = secrets.token_hex(32)
        grant(self.root, self.writer, self.digest("old"))
        self.client_keys["omp"] = self.call("alex", "open_omp")["token"]
        for device in ("old", "omp"):
            self.call(device, "session_list", expected=403)
            self.do(device, "show", expected=403)
        self.call("alex", "delegate", person="sam")
        self.call("sam", "session_new", title="Wrong actor", address=self.writer, expected=403)
        self.do("sam", "show", address=self.writer, expected=403)
        self.station.register("notes/alex/editor", "Editor")
        self.call("alex", "session_new", title="Ambiguous", expected=400)
        self.do("alex", "show")
        self.assertEqual(self.call("alex", "session_list")[0]["id"], self.chat["id"])
        self.assertEqual(self.model.calls, [])

    def test_single_guest_expiry_and_reinvitation(self):
        offered = self.do("alex", "offer", person="sam")
        self.do("alex", "offer", offered, person="lee", expected=409)
        self.do("sam", "offer", offered, person="lee", expected=403)
        active = self.do("sam", "take", offered)
        self.do("sam", "revoke", active, person="sam", expected=403)
        detached = self.do("sam", "detach", active)
        self.assertIsNone(detached["controller"])
        self.do("sam", "take", detached)
        self.station.db.execute("UPDATE shared_sessions SET expires_at=CURRENT_TIMESTAMP")
        self.do("sam", "show", expected=403)
        self.assertEqual(self.call("sam", "session_list"), [])
        expired = self.do("alex", "show")
        self.assertIsNone(expired["controller"])
        reinvited = self.do("alex", "offer", expired, person="sam")
        self.assertIsNone(reinvited["controller"])
        self.submit("sam", reinvited, expected=403)
        disable(self.station, "alex")
        self.do("sam", "show", expected=403)
        self.do("alex", "show", expected=401)

    def test_competing_takeovers_and_revoked_device(self):
        self.enroll("tablet", "sam")
        offered = self.do("alex", "offer", person="sam")
        barrier = Barrier(2)

        def claim(device):
            barrier.wait(timeout=5)
            return self.client.post(
                "/v1/call",
                headers={"Authorization": "Bearer " + self.client_keys[device]},
                json={
                    "op": "session_take",
                    "args": {"id": offered["id"], "epoch": str(offered["epoch"])},
                },
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            race = dict(zip(("sam", "tablet"), pool.map(claim, ("sam", "tablet"))))
        self.assertEqual(sorted(race.values()), [200, 409])
        winner, loser = sorted(race, key=race.get)
        taken = self.do(winner, "show")
        self.assertTrue(taken["is_controller"])
        self.submit(loser, taken, expected=403)
        self.do(loser, "take", taken, expected=403)
        revoke(self.station, self.digest(winner))
        self.do(winner, "show", expected=401)
        self.assertIsNone(self.do("alex", "show")["controller"])
        self.do("alex", "take", taken)
        self.submit("alex", offered, expected=409)

    def test_reoffer_crossing_expiry_requires_another_takeover(self):
        offered = self.do("alex", "offer", person="sam")
        active = self.do("sam", "take", offered)
        active = self.do("alex", "offer", active, person="sam")
        self.assertEqual(active["controller"], "sam")

        def expire_while_checking_recipient(station, _person):
            station.db.execute("UPDATE shared_sessions SET expires_at=CURRENT_TIMESTAMP")
            return True

        with patch("shared_sessions.knowledge.active", expire_while_checking_recipient):
            renewed = self.do("alex", "offer", active, person="sam")
        self.assertIsNone(renewed["controller"])
        self.submit("sam", renewed, expected=403)
        self.assertTrue(self.do("sam", "take", renewed)["is_controller"])

    def test_guest_expiring_during_admission_does_not_start_a_turn(self):
        offered = self.do("alex", "offer", person="sam")
        active = self.do("sam", "take", offered)

        def expire_while_checking_budget(station, _address):
            station.db.execute("UPDATE shared_sessions SET expires_at=CURRENT_TIMESTAMP")
            return station.db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]

        with patch("shared_sessions.check_dispatch", expire_while_checking_budget):
            self.submit("sam", active, expected=403)
        self.assertEqual(self.do("alex", "show")["turns"], [])
        self.assertEqual(self.model.calls, [])

    def test_damaged_usage_does_not_prevent_owner_revocation(self):
        self.submit()
        offered = self.do("alex", "offer", self.finished(), person="sam")
        self.station.db.execute("UPDATE shared_turns SET usage='not a JSON receipt'")
        self.do("alex", "revoke", offered, person="sam")
        self.do("sam", "show", expected=403)
        (turn,) = self.do("alex", "show")["turns"]
        self.assertEqual(turn["answer"], "Received")
        self.assertIsNone(turn["usage"])

    def test_guest_sees_only_valid_token_counts(self):
        self.submit()
        self.do("alex", "offer", self.finished(), person="sam")
        usage = {"input": 8, "output": 0, "cacheRead": -5, "cacheWrite": True, "debug": "private"}
        self.station.db.execute("UPDATE shared_turns SET usage=?", (json.dumps(usage),))
        (turn,) = self.do("sam", "show")["turns"]
        self.assertEqual(turn["usage"], {"input": 8, "output": 0})

    def test_in_flight_revoke_preserves_sponsor_and_deduplicates(self):
        self.model.resume.clear()
        offer = self.do("alex", "offer", person="sam")
        taken = self.do("sam", "take", offer)
        started = self.submit("sam", taken)
        self.assertTrue(self.model.started.wait(2))
        self.assertEqual(self.submit("sam", taken), started)
        self.submit("sam", taken, prompt="B", expected=409)
        self.do("alex", "take", started, expected=409)
        self.do("sam", "detach", started, expected=409)
        self.submit("sam", started, retry="next", expected=409)
        revoked = self.do("alex", "revoke", started, person="sam")
        self.do("sam", "show", expected=403)
        self.do("alex", "take", revoked, expected=409)
        self.model.resume.set()
        done = self.finished()
        self.assertEqual(done["turns"][0]["sponsor"], "sam")
        reclaimed = self.do("alex", "take", done)
        self.submit("alex", reclaimed, expected=409)
        self.submit("alex", reclaimed, prompt="B", retry="next")
        final = self.finished()
        self.assertEqual([t["sponsor"] for t in final["turns"]], ["sam", "alex"])
        self.assertEqual(
            self.model.calls,
            [
                (done["id"], "A", None, None),
                (done["id"], "B", done["omp_id"], "checkpoint-1"),
            ],
        )
        self.assertEqual(self.submit("alex", reclaimed, prompt="B", retry="next"), final)

    def test_simultaneous_retries_bill_once_and_preserve_prompt(self):
        prompt = "    keep indentation\n"
        barrier = Barrier(2)

        def send(_):
            barrier.wait(timeout=5)
            return self.submit(prompt=prompt)["turns"][0]["id"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(send, range(2))
        self.assertEqual(first, second)
        receipt = self.finished()
        self.assertEqual(receipt["turns"][0]["prompt"], prompt)
        self.assertEqual(self.model.calls, [(self.chat["id"], prompt, None, None)])
        self.submit(prompt=prompt.strip(), expected=409)

    def test_failure_blocks_replay_and_hides_diagnostics(self):
        self.submit(prompt="fail")
        chat = self.finished(status="uncertain")
        self.assertNotIn("sensitive", json.dumps(chat))
        self.assertEqual(self.submit(prompt="fail"), chat)
        self.submit(chat=chat, retry="new", expected=409)
        self.assertEqual(len(self.model.calls), 1)

    def test_persistence_failure_is_uncertain(self):
        self.station.db.execute("""CREATE TRIGGER fail_receipt BEFORE UPDATE ON shared_turns
            WHEN NEW.status='complete' BEGIN SELECT RAISE(ABORT, 'disk error'); END""")
        self.submit()
        result = self.finished(status="uncertain")
        self.assertIsNone(result["omp_id"])
        self.assertEqual(len(self.model.calls), 1)

    def test_admission_and_configuration_change(self):
        self.model.resume.clear()
        second = self.call("alex", "session_new", title="Two")
        third = self.call("alex", "session_new", title="Three")
        self.submit()
        self.submit(chat=second)
        self.submit(chat=third, expected=409)
        self.model.resume.set()
        first = self.finished()
        self.finished(second)
        self.model.profile = "different-provider"
        self.submit(chat=first, retry="more", expected=409)
        self.assertEqual(len(self.model.calls), 2)

    def test_second_process_cannot_recover_active_work(self):
        with (
            self.assertRaisesRegex(RuntimeError, "already being served"),
            SharedSessions(self.root, self.model).serving(),
        ):
            self.fail("A second host acquired the same registry")


class RecoveryTests(NamedProfiles):
    def test_startup_preserves_interrupted_turn_without_replaying(self):
        model = Model()
        with TestClient(app(self.root, model)) as active, patch.object(self, "client", active):
            sid = self.call("alex", "session_new", title="Lost response")["id"]
        self.station.db.execute(
            """INSERT INTO shared_turns(id,session_id,request_key,sponsor,prompt,status)
               VALUES('orphan',?,'key','alex','Synthetic','running')""",
            (sid,),
        )
        with TestClient(app(self.root, model)) as active, patch.object(self, "client", active):
            result = self.call("alex", "session_show", id=sid)
            self.assertEqual(result["turns"][0]["status"], "uncertain")
            self.assertEqual(model.calls, [])
            self.assertEqual(
                tuple(
                    self.station.db.execute(
                        "SELECT actor,action FROM events WHERE request_id='orphan'"
                    ).fetchone()
                ),
                ("alex", "session_turn_uncertain"),
            )
