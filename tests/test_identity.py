"""Identity policy and takeover checks on disposable registries."""

import argparse
import json
import secrets
import time
from contextlib import closing
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from test_accounts import NamedProfiles
from test_budgets import MeasuredModel

import identity
import ledger
from hosted import app, grant
from station import Station

CONFIG = {
    "issuer": "https://issuer.example.test",
    "client_id": "test-app",
    "authorization_endpoint": "https://issuer.example.test/authorize",
    "token_endpoint": "https://issuer.example.test/token",
    "jwks_uri": "https://issuer.example.test/keys",
    "redirect_uri": "http://127.0.0.1:43177/callback",
}


class IdentityTests(NamedProfiles):
    def setUp(self):
        super().setUp()
        self.model = MeasuredModel()
        self.client = self.enterContext(
            TestClient(app(self.root, self.model, knowledge_funding="local"))
        )
        self.parser = argparse.ArgumentParser()
        identity.add_commands(self.parser.add_subparsers(dest="cmd"))
        self.config = self.root / "identity.json"
        self.config.write_text(json.dumps(CONFIG))
        self.tickets = {}

    def admin(self, *args):
        identity.run_command(self.station, self.parser.parse_args(["identity", *args]))

    def enable(self):
        self.admin("configure", str(self.config))
        for name in ("alex", "sam"):
            self.admin("link", name, name + "-sub")

    def request(self, device, op, expected=200, **args):
        response = self.client.post(
            "/v1/call",
            json={"op": op, "session": "human-cli", "args": args},
            headers={
                "Authorization": "Bearer " + self.client_keys[device],
                "X-Medina-Login": self.tickets.get(device, ""),
            },
        )
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def login(self, device, **take):
        begin = self.request(device, "login_begin", **take)
        with patch("identity._claims", return_value=int(time.time()) + 600):
            answer = self.request(device, "login_finish", nonce=begin["nonce"])
        self.tickets[device] = answer["ticket"]
        return begin["nonce"]

    def test_no_device_or_legacy_bypass_and_parent_logout(self):
        self.enroll("other", "alex")
        self.client_keys["old"] = secrets.token_hex(32)
        grant(self.root, self.writer, self.digest("old"))
        self.client_keys["mail"] = self.request("alex", "open_omp")["token"]
        self.enable()
        self.request("mail", "inbox", 401)
        self.request("old", "whoami", 403)
        self.request("lee", "login_begin", 403)
        self.request("alex", "mine", 401)
        nonce = self.login("alex")
        self.request("alex", "login_finish", 401, nonce=nonce)
        self.tickets["other"] = self.tickets["alex"]
        self.request("other", "board", 401)
        self.request("alex", "board")
        self.client_keys["mail"] = self.request("alex", "open_omp")["token"]
        self.request("mail", "inbox")
        self.request("mail", "login_begin", 403)
        self.request("alex", "logout")
        self.request("mail", "inbox", 401)
        self.request("alex", "whoami", 401)

    def test_live_receivers_end_on_login_change_or_suspension(self):
        self.enable()
        self.login("alex")
        self.login("sam")
        watcher = self.request("sam", "qa_listen")
        self.assertEqual(len(self.request("alex", "directory", listening="1")), 1)
        self.login("sam")
        self.request("sam", "qa_listen", 403, listener=watcher["listener"])
        self.assertEqual(self.request("alex", "directory", listening="1"), [])
        self.request("sam", "qa_listen")
        self.request("sam", "logout")
        self.assertEqual(self.request("alex", "directory", listening="1"), [])
        self.login("sam")
        self.request("sam", "qa_listen")
        self.admin("suspend", "sam")
        self.assertEqual(self.request("alex", "directory", q="sam"), [])
        self.request("alex", "request", 403, to=self.reviewer, request_key="new", question="Hi")
        self.admin("resume", "sam")
        self.assertEqual(
            self.request("alex", "directory", q="sam")[0]["availability"], "queue_only"
        )

    def test_notification_channels_require_current_sign_in(self):
        self.enable()
        self.login("alex")
        self.login("sam")
        headers = {
            "Authorization": "Bearer " + self.client_keys["sam"],
            "X-Medina-Channel": "mail",
        }
        url = "wss://testserver/v1/notify"
        with (
            self.assertRaises(WebSocketDisconnect),
            self.client.websocket_connect(url, headers=headers),
        ):
            self.fail("Subscription admitted without sign-in")
        headers["X-Medina-Login"] = self.tickets["sam"]
        with self.client.websocket_connect(url, headers=headers) as stream:
            self.assertEqual(stream.receive_json(), {"event": "ready"})
            self.login("sam")
            self.request("alex", "request", to=self.reviewer, request_key="notice", question="Hi")
            self.assertEqual(stream.receive().get("code"), 1008)
        with (
            self.assertRaises(WebSocketDisconnect),
            self.client.websocket_connect(url, headers=headers),
        ):
            self.fail("Replaced login admitted")

    def test_knowledge_session_is_bound_to_the_parent_login(self):
        self.enable()
        self.request("alex", "open_knowledge", 401)
        self.login("alex")
        self.client_keys["agent"] = self.request("alex", "open_knowledge")["token"]
        self.assertEqual(self.request("agent", "kb_find"), [])
        self.request("agent", "qa_list", 403)
        self.request("alex", "logout")
        self.request("agent", "kb_find", 401)
        self.login("alex")
        self.request("agent", "kb_find", 401)
        self.client_keys["new"] = self.request("alex", "open_knowledge")["token"]
        self.assertEqual(self.request("new", "kb_find"), [])

    def test_successful_reauthentication_retires_only_that_devices_agent_tokens(self):
        self.enroll("tablet", "alex")
        self.enable()
        self.login("alex")
        self.login("tablet")
        self.client_keys["mail"] = self.request("alex", "open_omp")["token"]
        self.client_keys["kb"] = self.request("alex", "open_knowledge")["token"]
        self.client_keys["other"] = self.request("tablet", "open_knowledge")["token"]
        nonce = self.request("alex", "login_begin")["nonce"]
        with patch("identity._claims", side_effect=ValueError):
            self.request("alex", "login_finish", 401, nonce=nonce)
        self.request("mail", "inbox")
        self.request("kb", "kb_find")
        self.login("alex")
        self.request("mail", "inbox", 401)
        self.request("kb", "kb_find", 401)
        self.request("other", "kb_find")
        self.client_keys["fresh"] = self.request("alex", "open_omp")["token"]
        self.request("fresh", "inbox")

    def test_suspend_blocks_new_grants_enrollment_and_handoff_until_resume(self):
        self.enable()
        self.login("sam")
        self.login("alex")
        review = self.request(
            "alex", "request", to=self.reviewer, request_key="test", question="What changed?"
        )
        self.request("sam", "accept", id=review["id"])
        self.request("sam", "delegate", person="alex")
        session = self.request("sam", "session_new", title="Test")
        self.admin("suspend", "alex")
        for inactive in ("lee", "alex"):
            self.request("sam", "delegate", 400, person=inactive)
            self.request("sam", "session_offer", 400, id=session["id"], epoch="1", person=inactive)
        with self.assertRaisesRegex(ValueError, "suspended"):
            self.enroll("tablet", "alex")
        transfer = {"person": "alex", "request_key": "test", "id": review["id"]}
        self.request("sam", "handoff", 403, **transfer)
        self.admin("resume", "alex")
        self.assertEqual(self.request("sam", "handoff", **transfer)["assigned_to"], "alex")
        self.request("sam", "session_offer", id=session["id"], epoch="1", person="alex")
        self.enroll("tablet", "alex")
        self.request("tablet", "whoami", 401)

    def test_startup_refuses_key_only_registry_and_stale_restore(self):
        with self.assertRaisesRegex(RuntimeError, "requires OIDC"):
            app(self.root, require_oidc=True)
        self.enable()
        self.admin("suspend", "alex")
        checkpoint = self.root / "trusted.json"
        checkpoint.write_text(json.dumps(ledger.verify(self.station.db)))
        app(self.root, require_oidc=True, audit_anchor=checkpoint)
        with self.station.transaction():
            seq = self.station.db.execute("SELECT max(seq) FROM events").fetchone()[0]
            self.station.db.execute("DELETE FROM event_hashes WHERE seq=?", (seq,))
            self.station.db.execute("DELETE FROM events WHERE seq=?", (seq,))
            self.station.db.execute("UPDATE identity_links SET suspended=0")
        with self.assertRaisesRegex(ValueError, "before the trusted checkpoint"):
            app(self.root, require_oidc=True, audit_anchor=checkpoint)

    def test_take_requires_fresh_single_use_proof_for_this_revision_and_chat(self):
        self.enable()
        self.login("alex")
        self.login("sam")
        one, two = (self.request("alex", "session_new", title=t) for t in ("One", "Two"))
        for chat in (one, two):
            self.request("alex", "session_offer", id=chat["id"], epoch="1", person="sam")

        def take(chat, epoch, expected):
            self.request("sam", "session_take", expected, id=chat["id"], epoch=epoch)

        take(one, "2", 403)
        self.login("sam", id=one["id"], epoch="2")
        take(two, "2", 403)
        take(one, "3", 403)
        take(one, "2", 200)
        take(one, "2", 403)
        self.login("sam", id=two["id"], epoch="2")
        self.station.db.execute("UPDATE login_tokens SET take_until=unixepoch()")
        take(two, "2", 403)
        self.request("sam", "session_show", id=two["id"])

    def test_login_expiring_during_admission_cannot_start_or_charge_a_turn(self):
        self.enable()
        self.login("alex")
        self.login("sam")
        chat = self.request("alex", "session_new", title="One")
        package = self.request(
            "sam", "kb_propose", title="Schedule", body="Friday", source="Guide", base="0"
        )
        ref = {"id": package["id"], "revision": "1"}
        self.request("sam", "kb_publish", **ref)
        question = self.request("alex", "qa_propose", **ref, question="Day?", request_key="q")
        self.request("alex", "qa_send", id=question["id"], allow_model=self.model.model)

        def expire_while_checking_budget(station, _address):
            station.db.execute("UPDATE login_tokens SET expires=unixepoch()")
            return station.db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]

        with patch("shared_sessions.check_dispatch", expire_while_checking_budget):
            self.request(
                "alex", "session_send", 401, id=chat["id"], epoch="1", prompt="A", request_key="a"
            )
        self.assertEqual(self.request("alex", "session_show", id=chat["id"]), chat)
        with patch("budgets.check_dispatch", expire_while_checking_budget):
            self.request(
                "sam", "qa_draft", 401, id=question["id"], model=self.model.model, funding="local"
            )
        self.assertNotIn("turn", self.request("sam", "qa_show", id=question["id"]))
        self.assertIsNone(self.station.db.execute("SELECT 1 FROM knowledge_turns").fetchone())
        self.assertEqual(self.model.calls, [])

    def test_expiry_suspension_signout_and_permanent_subject(self):
        self.enable()
        self.login("alex")
        self.admin("suspend", "alex")
        self.request("alex", "inbox", 401)
        self.request("alex", "login_begin", 403)
        with self.assertRaises(ValueError):
            self.admin("link", "alex", "new-subject")
        with self.assertRaises(ValueError):
            self.admin("link", "lee", "alex-sub")
        self.admin("resume", "alex")
        self.request("alex", "inbox", 401)
        self.login("alex")
        self.admin("signout", "alex")
        self.request("alex", "inbox", 401)
        self.login("alex")
        self.station.db.execute("UPDATE login_tokens SET expires=unixepoch()")
        self.request("alex", "desk", 401)
        device = self.station.db.execute(
            "SELECT device FROM person_keys WHERE digest=?", (self.digest("alex"),)
        ).fetchone()[0]
        self.admin("revoke-device", device)
        self.request("alex", "login_begin", 401)
        self.assertIsNone(
            self.station.db.execute(
                "SELECT * FROM login_tokens WHERE device=?", (device,)
            ).fetchone()
        )

    def test_signout_during_exchange(self):
        self.enable()
        nonce = self.request("alex", "login_begin")["nonce"]

        def signout(*_):
            other = Station(self.root, initialize=False)
            with closing(other.db):
                identity.run_command(other, self.parser.parse_args(["identity", "signout", "alex"]))
            return int(time.time()) + 60

        with patch("identity._claims", side_effect=signout):
            self.request("alex", "login_finish", 401, nonce=nonce)
        self.assertEqual(
            self.station.db.execute("SELECT count(*) FROM login_tokens").fetchone()[0], 0
        )

    def test_token_validation_and_redaction(self):
        self.enable()
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key(), as_dict=True)
        jwk["kid"] = "test"
        for change in (
            {"iss": "other"},
            {"sub": "sam-sub"},
            {"aud": "other"},
            {"aud": ["test-app", "other"]},
            {"nonce": "wrong"},
            {"auth_time": int(time.time()) - 3600},
            {"exp": 1},
            {"azp": "other"},
            {"auth_time": None},
            {},
        ):
            nonce = self.request("alex", "login_begin")["nonce"]
            now = int(time.time())
            claims = {
                "iss": CONFIG["issuer"],
                "sub": "alex-sub",
                "aud": "test-app",
                "iat": now,
                "auth_time": now,
                "exp": now + 600,
                "nonce": nonce,
            } | change
            token = jwt.encode(claims, private, algorithm="RS256", headers={"kid": "test"})
            if not change:
                token = token[:-7] + "invalid"
            with patch("identity._fetch", side_effect=[{"id_token": token}, {"keys": [jwk]}]):
                response = self.request(
                    "alex", "login_finish", 401, nonce=nonce, verifier="a" * 48, code="private-code"
                )
                self.assertNotIn(token, str(response))
        history = list(map(dict, self.station.db.execute("SELECT * FROM events")))
        self.assertNotIn("private-code", str(history))
        self.assertNotIn("alex-sub", str(history))
        self.request("alex", "whoami", 401)

    def test_invalid_configuration_never_switches_mode(self):
        for override in (
            {"redirect_uri": "http://localhost:8000/callback"},
            {"client_secret": "not-supported"},
            {"issuer": "https://issuer.example.test:99999"},
            {"token_endpoint": "https://unrelated.example.test/token"},
            {"jwks_uri": "http://issuer.example.test/keys"},
        ):
            self.config.write_text(json.dumps(CONFIG | override))
            with self.assertRaises(ValueError):
                self.admin("configure", str(self.config))
        self.request("alex", "whoami")
