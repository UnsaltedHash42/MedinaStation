"""Hosted text conversations. Control belongs to one enrolled device at a time."""

import fcntl
import json
import logging
import sqlite3
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Protocol
from uuid import uuid4

import consultations
import identity
import knowledge
from access import authorized, checked_handle
from budgets import check_dispatch
from station import Station, string
from usage import measured_counts


class Runner(Protocol):
    profile: str
    model: str

    def __call__(
        self,
        session_id: str,
        prompt: str,
        previous_id: str | None,
        checkpoint: str | None,
    ) -> dict: ...


MAX_ACTIVE = 2
OPERATIONS = {
    "session_new",
    "session_list",
    "session_show",
    "session_offer",
    "session_take",
    "session_detach",
    "session_revoke",
    "session_send",
}


class SessionConflict(Exception):
    pass


SESSION_ACCESS = """
    FROM shared_sessions c JOIN agents a ON a.id=c.agent
    JOIN people owner ON owner.handle=a.owner AND owner.disabled=0
    LEFT JOIN people guest ON guest.handle=c.guest AND guest.disabled=0
                          AND c.expires_at>CURRENT_TIMESTAMP
    LEFT JOIN person_keys k ON k.device=c.controller_device
                          AND k.person IN (a.owner, guest.handle)
    WHERE :person IN (a.owner,guest.handle)
"""


def _visible(s: Station, device: str, sid: str | None = None) -> list[dict]:
    rows = s.db.execute(
        f"""SELECT c.id,c.title,c.omp_id,c.epoch,c.created_at,a.address,a.owner,
                   guest.handle AS guest,c.expires_at,c.offered,
                   k.person AS controller,k.device AS writer
            {SESSION_ACCESS} AND (:sid IS NULL OR c.id=:sid)
            ORDER BY c.rowid DESC""",
        {"person": s.principal, "sid": sid},
    )
    sessions = []
    for row in rows:
        item = dict(row)
        guest, expires = item.pop("guest"), item.pop("expires_at")
        item["is_controller"] = item.pop("writer") == device
        item["offered_to"] = guest if item.pop("offered") else None
        item["grants"] = [{"person": guest, "expires_at": expires}] if guest else []
        sessions.append(item)
    return sessions


def _snapshot(s: Station, device: str, sid: str) -> dict:
    visible = _visible(s, device, sid)
    if not visible:
        raise PermissionError("No access to this conversation")
    item = visible[0]
    if identity.provider(s):
        item["reauthenticate_on_take"] = True
    turns = s.db.execute(
        """SELECT id,request_key,sponsor,prompt,answer,model,usage,status,created_at
           FROM shared_turns WHERE session_id=? ORDER BY rowid""",
        (sid,),
    )
    # Bad metering data must never block a guest revocation or expose provider metadata.
    item["turns"] = [dict(row, usage=measured_counts(row["usage"]) or None) for row in turns]
    return item


def _change_control(s: Station, device: str, item: dict, op: str, args: dict) -> None:
    sid = item["id"]
    owner = item["owner"] == s.principal
    guest = item["grants"][0]["person"] if item["grants"] else None
    subject = None
    if op in ("session_offer", "session_revoke"):
        if not owner:
            raise PermissionError("Only the owner can manage sharing")
        subject = checked_handle(args["person"])
        if op == "session_offer":
            if subject == s.principal or not knowledge.active(s, subject):
                raise ValueError("Choose another active account")
            if guest and guest != subject:
                raise SessionConflict("Revoke the current guest before inviting another")
            # A grant can expire while we load a long transcript. Check the old
            # deadline at renewal so the new offer cannot revive a stale writer.
            s.db.execute(
                """UPDATE shared_sessions SET guest=?, expires_at=datetime('now','+24 hours'),
                   offered=1,controller_device=CASE
                       WHEN ? OR (guest=? AND expires_at>CURRENT_TIMESTAMP) THEN controller_device END,
                   epoch=epoch+1 WHERE id=?""",
                (subject, item["controller"] == item["owner"], subject, sid),
            )
        else:
            if subject != guest:
                raise ValueError("No active invitation for this person")
            s.db.execute(
                """UPDATE shared_sessions SET guest=NULL,expires_at=NULL,offered=0,
                   controller_device=CASE WHEN ? THEN controller_device END,
                   epoch=epoch+1 WHERE id=?""",
                (item["controller"] == item["owner"], sid),
            )
    elif op == "session_take":
        if not owner and item["offered_to"] != s.principal:
            raise PermissionError("An offer is required to take control")
        s.db.execute(
            "UPDATE shared_sessions SET controller_device=?,offered=0,epoch=epoch+1 WHERE id=?",
            (device, sid),
        )
    elif op == "session_detach":
        if not item["is_controller"]:
            raise PermissionError("Only the controlling device can detach")
        s.db.execute(
            """UPDATE shared_sessions SET controller_device=NULL,offered=?,epoch=epoch+1
               WHERE id=?""",
            (not owner or item["offered_to"] is not None, sid),
        )
    s.record(op, item["address"], subject=subject, session=sid)


class SharedSessions:
    def __init__(
        self, root: Path, runner: Runner | None, *, knowledge_funding: str | None = None
    ) -> None:
        self.root = root
        self.runner = runner
        if knowledge_funding is not None and (
            knowledge_funding not in consultations.FUNDING or runner is None
        ):
            raise ValueError("Knowledge model turns require host funding and an OMP profile")
        self.knowledge_funding = knowledge_funding
        self.pool: ThreadPoolExecutor | None = None

    @contextmanager
    def serving(self):
        # Only the sole host can conclude that a previous worker has disappeared.
        with (self.root / ".host.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("This registry is already being served") from exc
            s = Station(self.root, initialize=False)
            with closing(s.db), s.transaction():
                consultations.recover(s)
                for row in s.db.execute(
                    "SELECT id FROM shared_turns WHERE status='running'"
                ).fetchall():
                    self._finish(s, row["id"], None)
            with ThreadPoolExecutor(max_workers=MAX_ACTIVE) as pool:
                self.pool = pool
                try:
                    yield
                finally:
                    self.pool = None

    def call(
        self, s: Station, digest: str, op: str, address: str | None, args: dict
    ) -> dict | list:
        with s.transaction():
            device = identity.named(s, digest)["device"]
            if op == "session_list":
                return _visible(s, device)
            if op == "session_new":
                owned = [a for a in authorized(s, s.principal, address) if a["access"] == "owner"]
                if not owned:
                    raise PermissionError("Select an agent you own")
                if len(owned) != 1:
                    raise ValueError("Select an agent with --as project/owner/name")
                if not self.runner:
                    raise SessionConflict("The host has not enabled shared OMP conversations")
                sid = str(uuid4())
                s.db.execute(
                    """INSERT INTO shared_sessions(id,agent,title,controller_device,profile)
                       VALUES(?,?,?,?,?)""",
                    (
                        sid,
                        owned[0]["id"],
                        string(args["title"], "title", 120),
                        device,
                        self.runner.profile,
                    ),
                )
                s.record(op, owned[0]["address"], session=sid)
                return _snapshot(s, device, sid)

            sid = string(args["id"], "session ID", 36)
            item = _snapshot(s, device, sid)
            if op == "session_show":
                return item
            if op == "session_send":
                prompt = args["prompt"]
                string(prompt, "prompt", 4000)  # Preserve indentation and exact retry content.
                retry = string(args["request_key"], "request key", 100)
                for turn in item["turns"]:
                    if turn["request_key"] == retry:
                        if turn["sponsor"] == s.principal and turn["prompt"] == prompt:
                            return item
                        raise SessionConflict("Request key already used for another turn")
                if not item["is_controller"]:
                    raise PermissionError("Only the controlling device can send")
            if str(item["epoch"]) != args["epoch"]:
                raise SessionConflict("Session changed. Refresh before continuing.")
            if op != "session_revoke" and item["turns"]:
                status = item["turns"][-1]["status"]
                if status == "running":
                    raise SessionConflict("Wait for the current turn to finish")
                if status == "uncertain":
                    raise SessionConflict("Turn outcome uncertain. Start a new conversation.")
            if op != "session_send":
                _change_control(s, device, item, op, args)
                return _snapshot(s, device, sid)

            pool = self.pool
            if self.runner is None or pool is None:
                raise SessionConflict("The host has not enabled shared OMP conversations")
            binding = s.db.execute(
                "SELECT profile,checkpoint FROM shared_sessions WHERE id=?", (sid,)
            ).fetchone()
            if binding["profile"] != self.runner.profile:
                raise SessionConflict("Host model configuration changed. Start a new conversation.")
            if item["omp_id"] and not binding["checkpoint"]:
                raise SessionConflict("Missing conversation checkpoint")
            accepted_at = check_dispatch(s, item["address"])
            if consultations.running(s) >= MAX_ACTIVE:
                raise SessionConflict("Shared OMP workers are busy")
            turn_id = str(uuid4())
            s.db.execute(
                """INSERT INTO shared_turns(id,session_id,request_key,sponsor,prompt,model,device,status,created_at)
                   VALUES(?,?,?,?,?,?,?,'running',?)""",
                (turn_id, sid, retry, s.principal, prompt, self.runner.model, device, accepted_at),
            )
            s.db.execute("UPDATE shared_sessions SET epoch=epoch+1 WHERE id=?", (sid,))
            s.record("session_turn_started", item["address"], request_id=turn_id, session=sid)
            accepted = _snapshot(s, device, sid)
            # A login can expire while we read history and check the sponsor's budget.
            if s.check_access:
                s.check_access()

        # Commit before launching OMP. Never hold a registry lock during a provider request.
        try:
            job = pool.submit(
                self._run, turn_id, sid, prompt, item["omp_id"], binding["checkpoint"]
            )
            job.add_done_callback(lambda done: self._check_outcome(turn_id, done))
        except RuntimeError:
            self._uncertain(turn_id)
        return accepted

    def _run(
        self,
        turn_id: str,
        sid: str,
        prompt: str,
        previous: str | None,
        checkpoint: str | None,
    ) -> None:
        result = self.runner(sid, prompt, previous, checkpoint)
        if (previous and result["omp_id"] != previous) or result["model"] != self.runner.model:
            raise ValueError("Unexpected OMP session or model")
        s = Station(self.root, initialize=False)
        with closing(s.db), s.transaction():
            self._finish(s, turn_id, result)

    def _check_outcome(self, turn_id: str, job: Future) -> None:
        if job.cancelled() or job.exception() is not None:
            self._uncertain(turn_id)

    def _uncertain(self, turn_id: str) -> None:
        # Provider errors can include secrets. Never log them or retry a possible charge.
        try:
            s = Station(self.root, initialize=False)
            with closing(s.db), s.transaction():
                self._finish(s, turn_id, None)
        except (sqlite3.Error, OSError):
            logging.getLogger(__name__).error(
                "Could not mark turn %s uncertain. Restore storage and restart the host.",
                turn_id,
            )

    @staticmethod
    def _finish(s: Station, turn_id: str, result: dict | None) -> None:
        row = s.db.execute(
            """SELECT t.sponsor,t.device,t.session_id,a.address FROM shared_turns t
               JOIN shared_sessions c ON t.session_id=c.id JOIN agents a ON c.agent=a.id
               WHERE t.id=? AND t.status='running'""",
            (turn_id,),
        ).fetchone()
        if not row:
            return
        sid = row["session_id"]
        status = "complete" if result else "uncertain"
        if result:
            s.db.execute(
                "UPDATE shared_sessions SET omp_id=?,checkpoint=? WHERE id=?",
                (result["omp_id"], result["checkpoint"], sid),
            )
        data = result or {}
        s.db.execute(
            "UPDATE shared_turns SET status=?,answer=?,usage=? WHERE id=?",
            (status, data.get("answer"), json.dumps(data.get("usage")), turn_id),
        )
        s.principal = row["sponsor"]
        s.device = row["device"]
        s.record("session_turn_" + status, row["address"], request_id=turn_id, session=sid)
