"""One-way WebSocket wake-ups. The registry remains the source of truth."""

import asyncio
import hashlib
import json
import re
import sqlite3
from contextlib import closing, suppress
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocket, WebSocketDisconnect

import identity
import receivers
from access import UnknownCredential, authenticate
from station import Station, string

RECHECK_SECONDS = 4
# Uvicorn counts long-lived sockets toward the host's 32 connection limit.
MAX_LISTENERS = 16


def replies(s: Station, agent: str, offset: int = 0, limit: int = 20) -> list[dict]:
    """Catch up after coalesced notices without reading any reply bodies."""
    # Request creation order can differ from reply order.
    rows = s.db.execute(
        """SELECT r.id, a.address AS reviewer FROM events e
           JOIN requests r ON r.id=e.request_id JOIN agents a ON a.id=r.recipient
           WHERE e.action='reply' AND r.sender=? AND r.state='answered'
           ORDER BY e.seq DESC LIMIT ? OFFSET ?""",
        (agent, limit, offset),
    )
    return [dict(row) for row in rows]


def mail_status(s: Station, agent: str) -> dict:
    """Summarize current work without opening Relay or acknowledging any messages."""
    pending = 0
    stamp = hashlib.sha256()
    for row in s.db.execute(
        """SELECT id,state,assigned_to,accepted_by FROM requests
           WHERE recipient=? AND state!='answered' ORDER BY rowid""",
        (agent,),
    ):
        pending += 1
        stamp.update(json.dumps(tuple(row)).encode())
    # Recovery may finish an older pending delivery after a newer reply.
    answered = s.db.execute(
        "SELECT count(*) FROM requests WHERE sender=? AND state='answered'",
        (agent,),
    ).fetchone()[0]
    last = replies(s, agent, limit=1) if answered else []
    stamp.update(str(answered).encode())
    return {
        "pending": pending,
        "latest_reply": last[0]["id"] if last else None,
        "version": stamp.hexdigest(),
    }


def _check(
    root: Path,
    channel: str,
    address: str | None,
    digest: str,
    ticket: str,
    workload: bool,
    snapshot: bool,
) -> tuple[tuple, object]:
    s = Station(root, initialize=False)
    with closing(s.db), s.db:
        s.db.execute("BEGIN")
        identity.enforce(s, digest, ticket, workload)
        actor, device = authenticate(s, digest, address, workload=workload)
        if not device or (channel == "consult" and (workload or actor["access"] != "owner")):
            raise PermissionError("Subscription unavailable")
        key = (channel, actor["address"], actor["id"], device)
        if not snapshot:
            return key, None
        if channel == "mail":
            return key, mail_status(s, actor["id"])["version"]
        paused = s.db.execute(
            "SELECT 1 FROM question_pauses WHERE agent=?", (actor["id"],)
        ).fetchone()
        return key, (bool(paused), receivers.pending(s, actor["id"]))


class Notifications:
    """One coalescing event per connection, owned by the host's event loop."""

    def __init__(self, root: Path):
        self.root = root
        self.listeners: dict[asyncio.Event, tuple] = {}

    def changed(self, op: str, result: object) -> None:
        # Use only server-resolved recipients after a successful commit.
        if not self.listeners or not isinstance(result, dict):
            return
        if op in ("request", "accept", "reply", "handoff"):
            channel = "mail"
            targets = {result["reviewer"]}
            if op == "reply":
                targets.add(result["requester"])
        elif op in ("qa_send", "qa_cancel", "qa_answer", "qa_decline", "qa_approve"):
            if not result.get("sent_at") or "reference" not in result:
                return
            channel, targets = "consult", {result["reference"]["agent"]}
        elif op in ("qa_pause", "qa_resume"):
            channel, targets = "consult", {result["address"]}
        elif op in ("kb_withdraw", "kb_publish"):
            channel, targets = "consult", {result["agent"]}
        else:
            return
        for wake, (kind, address, agent, _) in self.listeners.items():
            if channel == kind and (address in targets or agent in targets):
                wake.set()

    async def subscribe(self, socket: WebSocket) -> None:
        headers = socket.headers
        channel = headers.get("x-medina-channel")
        auth = headers.get("authorization", "")
        if (
            socket.url.scheme != "wss"
            or "origin" in headers
            or socket.scope["query_string"]
            or channel not in ("mail", "consult")
            or not re.fullmatch(r"Bearer (?:mail_)?[a-f0-9]{64}", auth)
            or len(self.listeners) >= MAX_LISTENERS
        ):
            await socket.close(code=1008)
            return
        wake = asyncio.Event()
        try:
            address = headers.get("x-medina-agent")
            if address is not None:
                address = string(address, "agent", 98)
            params = (
                self.root,
                channel,
                address,
                hashlib.sha256(auth[7:].encode()).hexdigest(),
                headers.get("x-medina-login", ""),
                auth.startswith("Bearer mail_"),
            )
            key, _ = await run_in_threadpool(_check, *params, False)
            if len(self.listeners) >= MAX_LISTENERS:
                await socket.close(code=1013)
                return
            self.listeners[wake] = key
            # Observe changes before taking the baseline used to suppress duplicate hints.
            current, version = await run_in_threadpool(_check, *params, True)
            if current != key:
                raise PermissionError("Subscription changed")
            await socket.accept()
            await socket.send_json({"event": "ready"})
            # Client data has no meaning on this channel. Detect disconnects even while idle.
            incoming = asyncio.create_task(socket.receive())
            incoming.add_done_callback(lambda _: wake.set())
            try:
                while True:
                    try:
                        async with asyncio.timeout(RECHECK_SECONDS):
                            await wake.wait()
                    except TimeoutError:
                        pass
                    if incoming.done():
                        if incoming.result()["type"] != "websocket.disconnect":
                            await socket.close(code=1008)
                        return
                    changed = wake.is_set()
                    wake.clear()
                    current, update = await run_in_threadpool(_check, *params, changed)
                    if current != key:
                        raise PermissionError("Subscription changed")
                    if changed and update != version:
                        version = update
                        await socket.send_json({"event": "changed"})
            finally:
                incoming.cancel()
                with suppress(asyncio.CancelledError):
                    await incoming
        except (UnknownCredential, PermissionError, ValueError):
            await socket.close(code=1008)
        except sqlite3.Error:
            await socket.close(code=1011)
        except WebSocketDisconnect:
            pass
        finally:
            self.listeners.pop(wake, None)
