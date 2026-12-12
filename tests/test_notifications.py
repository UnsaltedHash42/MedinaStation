"""Only subscribed, currently authorized clients get content-free wake-ups."""

import asyncio
import json
import secrets
import ssl
import sys
import unittest
from contextlib import contextmanager
from unittest.mock import AsyncMock, Mock, patch

import anyio
import websockets
from starlette.websockets import WebSocketDisconnect
from test_accounts import NamedProfiles
from websockets.asyncio.client import connect
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosedError, InvalidStatus
from websockets.frames import Close
from websockets.http11 import Response

import notifications
import remote
from access import revoke
from hosted import grant


def receive(socket):
    async def bounded():
        with anyio.fail_after(3):
            return await socket._send_rx.receive()

    return socket.portal.call(bounded)


class Subscriptions(NamedProfiles):
    def setUp(self):
        super().setUp()
        self.enterContext(self.client)
        self.enterContext(patch.object(notifications, "RECHECK_SECONDS", 0.1))

    def connect(self, key, channel="mail", address=None, url="wss://testserver/v1/notify", **more):
        headers = {
            "Authorization": "Bearer " + self.client_keys[key],
            "X-Medina-Channel": channel,
            **more,
        }
        if address:
            headers["X-Medina-Agent"] = address
        return self.client.websocket_connect(url, headers=headers)

    def denied(self, *args, **kwargs):
        with self.assertRaises(WebSocketDisconnect), self.connect(*args, **kwargs):
            self.fail("Unauthorized subscription accepted")

    @contextmanager
    def listen(self, *args, **kwargs):
        with self.connect(*args, **kwargs) as socket:
            self.event(socket, "ready")
            yield socket

    def event(self, socket, event="changed"):
        frame = receive(socket)
        self.assertEqual(set(frame), {"type", "text"})
        self.assertEqual(json.loads(frame["text"]), {"event": event})

    def closed(self, socket):
        frame = receive(socket)
        self.assertEqual((frame["type"], frame.get("code")), ("websocket.close", 1008))

    def test_handshake_and_credential_boundaries(self):
        self.client_keys["unknown"] = secrets.token_hex(32)
        self.client_keys["legacy"] = secrets.token_hex(32)
        grant(self.root, self.reviewer, self.digest("legacy"))
        self.client_keys["kb"] = self.call("sam", "open_knowledge")["token"]
        self.client_keys["omp"] = self.call("sam", "open_omp")["token"]
        for key in ("unknown", "legacy", "kb"):
            self.denied(key)
            self.denied(key, "consult")
        self.denied("sam", url="ws://testserver/v1/notify")
        self.denied("sam", url="wss://testserver/v1/notify?unexpected=1")
        self.denied("sam", Origin="https://example.test")
        self.denied("sam", "invalid")
        self.denied("alex", address=self.reviewer)
        self.denied("omp", address=self.writer)
        self.denied("omp", "consult")
        self.call("kb", "mail_status", expected=403)
        self.call("legacy", "mail_status", expected=403)
        self.call("omp", "replies", address=self.writer, expected=403)
        self.call("sam", "mail_status", extra="1", expected=400)
        self.call("sam", "replies", offset="-1", expected=400)
        self.station.register("test/sam/other", "Writer")
        self.denied("sam")
        with self.listen("sam", address=self.reviewer) as socket:
            socket.send_text("unexpected")
            self.closed(socket)

    def test_fanout_priority_and_recipient_isolation(self):
        self.client_keys["omp"] = self.call("sam", "open_omp")["token"]
        with (
            self.listen("sam") as human,
            self.listen("omp") as agent,
            self.listen("lee") as other,
            self.listen("sam", "consult") as private,
        ):
            rid = self.send()
            self.event(human)
            self.event(agent)
            with patch("station.Workspace", side_effect=AssertionError("Relay read")):
                status = self.call("omp", "mail_status")
                self.assertEqual(set(status), {"pending", "latest_reply", "version"})
                self.assertEqual(status["pending"], 1)
            self.assertEqual(self.send(), rid)
            self.assertEqual(self.call("sam", "mail_status"), status)
            self.assertEqual(self.call("alex", "directory", listening="1"), [])
            for socket in (other, private, human, agent):
                socket.send_text("close")
                self.closed(socket)

    def test_recheck_idle_and_active_grants(self):
        self.call("sam", "delegate", person="lee")
        self.denied("lee", "consult", self.reviewer)
        with self.listen("lee", address=self.reviewer) as socket:
            self.call("sam", "undelegate", person="lee")
            self.send()
            self.closed(socket)
        with self.listen("sam") as socket:
            revoke(self.station, self.digest("sam"))
            self.closed(socket)

    def test_capacity_falls_back_to_http_and_releases_slot(self):
        with patch.object(notifications, "MAX_LISTENERS", 1):
            with self.listen("alex") as active:
                self.denied("sam")
                self.assertEqual(self.call("sam", "mail_status")["pending"], 0)
                active.send_text("close")
                self.closed(active)
            with self.listen("sam"):
                pass

    def test_private_draft_never_wakes_mail_or_another_owner(self):
        pkg = self.call("sam", "kb_propose", title="Date", source="Note", body="Friday", base="0")
        ref = {"id": pkg["id"], "revision": "1"}
        self.call("sam", "kb_publish", **ref)
        with self.listen("sam", "consult") as private, self.listen("sam") as mail:
            for key in ("discard", "send"):
                rid = self.call("alex", "qa_propose", request_key=key, question="Private", **ref)[
                    "id"
                ]
                if key == "discard":
                    self.call("alex", "qa_cancel", id=rid)
            self.call("alex", "qa_send", id=rid)
            self.event(private)
            self.call("sam", "kb_withdraw", **ref)
            self.event(private)
            mail.send_text("close")
            self.closed(mail)
            self.assertEqual(self.call("alex", "directory", listening="1"), [])

    def test_reply_order_and_catch_up_are_mailbox_scoped(self):
        first = self.send()
        second = self.call("alex", "request", to=self.reviewer, question="Other", request_key="v2")[
            "id"
        ]
        self.client_keys["omp"] = self.call("alex", "open_omp")["token"]
        for rid in (second, first):
            self.call("sam", "accept", id=rid)
            self.call("sam", "reply", id=rid, answer="Private")
        with patch("station.Workspace", side_effect=AssertionError("Relay read")):
            replies = self.call("omp", "replies")
            self.assertEqual(
                replies, [{"id": rid, "reviewer": self.reviewer} for rid in (first, second)]
            )
            self.assertEqual(self.call("alex", "replies", offset="1"), replies[1:])
            self.assertEqual(self.call("lee", "replies"), [])
            self.assertEqual(self.call("sam", "replies"), [])
            self.assertEqual(self.call("alex", "mail_status")["latest_reply"], first)


class WorkstationNotifications(unittest.TestCase):
    def test_bad_subscription_headers_fail_before_connecting(self):
        with (
            patch.object(remote, "_connection", return_value=("https://example.test", None, {})),
            patch.object(connect, "create_connection") as connection,
        ):
            for address in ("", "a" * 99, "docs/alex/writer\n"):
                with self.assertRaises(ValueError):
                    asyncio.run(remote._subscribe("mail", address))
            connection.assert_not_called()

    def test_never_follow_notification_redirects(self):
        response = Response(307, "Temporary Redirect", Headers(Location="wss://other.test/"))
        stream = Mock(handshake=AsyncMock(side_effect=InvalidStatus(response)))
        with (
            patch.object(remote, "_connection", return_value=("https://example.test", None, {})),
            patch.object(connect, "create_connection", return_value=stream) as connection,
        ):
            self.assertIsNone(asyncio.run(remote._subscribe("mail", None)))
            connection.assert_awaited_once()

    def test_websocket_unavailable_or_unsupported(self):
        with patch.dict(sys.modules, {"websockets.asyncio.client": None}):
            self.assertIsNone(asyncio.run(remote._subscribe("mail", None)))
        with patch.object(websockets, "__version__", "13.0"):
            self.assertIsNone(asyncio.run(remote._subscribe("mail", None)))

    def test_gaps_recover_without_needing_another_message(self):
        first, second = AsyncMock(), AsyncMock()
        first.recv.side_effect = [json.dumps({"event": "ready"}), TimeoutError, ConnectionError]
        second.recv.return_value = json.dumps({"event": "ready"})
        refresh, offline = Mock(side_effect=[True, True, False]), Mock()
        with (
            patch.object(remote, "_subscribe", side_effect=[first, second]),
            patch("remote.asyncio.sleep") as delay,
        ):
            remote.watch_notifications("mail", None, refresh, offline)
        self.assertEqual(refresh.call_count, 3)
        offline.assert_called_once()
        delay.assert_called_once_with(1)
        first.close.assert_called_once()
        second.close.assert_called_once()

    def test_stalled_upgrade_falls_back_then_recovers(self):
        stalled, working = AsyncMock(), AsyncMock()
        stalled.recv.side_effect = TimeoutError
        working.recv.return_value = json.dumps({"event": "ready"})
        result = []
        with (
            patch.object(remote, "_subscribe", side_effect=[stalled, working]),
            patch("remote.asyncio.sleep") as delay,
        ):
            remote.watch_notifications(
                "consult", None, lambda live: result.append(live) or not live, self.fail
            )
        self.assertEqual(result, [False, True])
        delay.assert_called_once_with(20)

    def test_policy_close_and_invalid_notices_do_not_retry(self):
        stream = AsyncMock()
        refresh, offline = Mock(), Mock()
        for item, error in (
            (ConnectionClosedError(Close(1008, ""), None), PermissionError),
            (json.dumps({"event": "ready", "text": "unexpected"}), ValueError),
            (ssl.SSLCertVerificationError(), ssl.SSLCertVerificationError),
        ):
            stream.recv.side_effect = [item]
            with patch.object(remote, "_subscribe", return_value=stream), self.assertRaises(error):
                remote.watch_notifications("mail", None, refresh, offline)
        refresh.assert_not_called()
        offline.assert_not_called()
