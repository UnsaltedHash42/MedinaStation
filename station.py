"""MedinaStation registry, durable review queue and participant threads."""

import re
import sqlite3
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from agent_relay import PeerSpec, Workspace

import ledger


def string(value: object, label: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label} must contain 1–{limit} characters")
    return value.strip()


class Station:
    def __init__(self, root: Path, *, initialize: bool = True) -> None:
        self.principal: str | None = None
        self.device: str | None = None
        self.check_access: Callable[[], None] | None = None
        self.accepts_mail: Callable[[str], bool] | None = None
        self.root = root.resolve()
        if initialize:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        uri = (self.root / "station.db").as_uri()
        mode = "rwc" if initialize else "rw"
        self.db = sqlite3.connect(f"{uri}?mode={mode}", uri=True, timeout=15, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        if not initialize:
            return
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS agents(
                id TEXT PRIMARY KEY, address TEXT NOT NULL UNIQUE, project TEXT NOT NULL,
                owner TEXT NOT NULL, role TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(
                id TEXT PRIMARY KEY, agent TEXT NOT NULL REFERENCES agents(id));
            CREATE TABLE IF NOT EXISTS requests(
                id TEXT PRIMARY KEY, sender TEXT NOT NULL REFERENCES agents(id),
                recipient TEXT NOT NULL REFERENCES agents(id), client_key TEXT NOT NULL,
                sender_session TEXT NOT NULL REFERENCES sessions(id), reviewer_session TEXT REFERENCES sessions(id),
                sponsor TEXT, state TEXT NOT NULL, pending_text TEXT, question_id TEXT, reply_id TEXT,
                accepted_at TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(sender, client_key));
        """)

        self.upgrade()

    def upgrade(self) -> None:
        """Upgrade older local and hosted registries under the same writer lock."""
        with self.transaction():
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version > 6:
                raise RuntimeError("Registry requires a newer MedinaStation version")
            if version == 0:
                for column in ("requested_by", "accepted_by", "assigned_to"):
                    self.db.execute(f"ALTER TABLE requests ADD COLUMN {column} TEXT")
                self.db.execute("""CREATE TABLE people (
                    handle TEXT PRIMARY KEY, disabled INTEGER NOT NULL DEFAULT 0)""")
                self.db.execute("""CREATE TABLE person_keys (
                    digest TEXT PRIMARY KEY, person TEXT NOT NULL REFERENCES people(handle),
                    device TEXT NOT NULL UNIQUE)""")
                self.db.execute("""CREATE TABLE delegates (
                    agent TEXT NOT NULL REFERENCES agents(id), person TEXT NOT NULL REFERENCES people(handle),
                    expires_at TEXT NOT NULL, PRIMARY KEY(agent, person))""")
                self.db.execute("""CREATE TABLE events (
                    seq INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    actor TEXT, action TEXT NOT NULL, address TEXT, subject TEXT,
                    request_id TEXT, session TEXT)""")
            if version < 2:
                self.db.execute("""CREATE TABLE mail_tokens (
                    digest TEXT PRIMARY KEY,
                    device TEXT NOT NULL REFERENCES person_keys(device) ON DELETE CASCADE,
                    agent TEXT NOT NULL REFERENCES agents(id), expires_at TEXT NOT NULL)""")
                self.db.execute("""CREATE TABLE handoffs (
                    agent TEXT NOT NULL REFERENCES agents(id), retry_key TEXT NOT NULL,
                    request_id TEXT NOT NULL REFERENCES requests(id), person TEXT NOT NULL,
                    PRIMARY KEY(agent, retry_key))""")
            if version < 3:
                self.db.execute("""CREATE TABLE shared_sessions (
                    id TEXT PRIMARY KEY, agent TEXT NOT NULL REFERENCES agents(id),
                    title TEXT NOT NULL, omp_id TEXT UNIQUE, profile TEXT NOT NULL, checkpoint TEXT,
                    controller_device TEXT REFERENCES person_keys(device) ON DELETE SET NULL,
                    guest TEXT REFERENCES people(handle), expires_at TEXT,
                    offered INTEGER NOT NULL DEFAULT 0, epoch INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
                self.db.execute("""CREATE TABLE shared_turns (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES shared_sessions(id),
                    request_key TEXT NOT NULL, sponsor TEXT NOT NULL REFERENCES people(handle),
                    prompt TEXT NOT NULL, answer TEXT, model TEXT, usage TEXT,
                    status TEXT NOT NULL CHECK(status IN ('running','complete','uncertain')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(session_id, request_key))""")
                self.db.execute("""CREATE UNIQUE INDEX one_unfinished_turn
                    ON shared_turns(session_id) WHERE status!='complete'""")
            if version < 4:
                import budgets

                self.db.execute("ALTER TABLE events ADD COLUMN device TEXT")
                self.db.execute("ALTER TABLE shared_turns ADD COLUMN device TEXT")
                self.db.execute("CREATE INDEX requests_recipient ON requests(recipient)")
                # Existing delegate tokens must stop at the original grant boundary.
                self.db.execute("""UPDATE mail_tokens AS m SET expires_at=min(m.expires_at,d.expires_at)
                    FROM person_keys k JOIN delegates d ON d.person=k.person
                    WHERE m.device=k.device AND m.agent=d.agent""")
                ledger.migrate(self.db)
                budgets.migrate(self.db)
                self.db.execute("""CREATE TABLE identity_provider (
                    id INTEGER PRIMARY KEY CHECK(id=1), config TEXT)""")
                self.db.execute("INSERT INTO identity_provider VALUES(1,NULL)")
                self.db.execute("""CREATE TABLE identity_links (
                    person TEXT PRIMARY KEY REFERENCES people(handle),
                    issuer TEXT NOT NULL, subject TEXT NOT NULL, suspended INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(issuer,subject))""")
                self.db.execute("""CREATE TABLE login_attempts (
                    device TEXT PRIMARY KEY REFERENCES person_keys(device) ON DELETE CASCADE,
                    nonce TEXT NOT NULL, started INTEGER NOT NULL, take_id TEXT, epoch TEXT)""")
                self.db.execute("""CREATE TABLE login_tokens (
                    device TEXT PRIMARY KEY REFERENCES person_keys(device) ON DELETE CASCADE,
                    digest TEXT NOT NULL UNIQUE, expires INTEGER NOT NULL,
                    take_id TEXT, epoch TEXT, take_until INTEGER)""")
                self.db.execute("PRAGMA user_version=4")
            if version < 5:
                import consultations
                import enrollment
                import knowledge

                enrollment.migrate(self.db)
                knowledge.migrate(self.db)
                consultations.migrate(self.db)
                self.db.execute("PRAGMA user_version=5")
            if version < 6:
                import receivers

                receivers.migrate(self.db)
                self.db.execute("PRAGMA user_version=6")
            for table in (
                "people",
                "person_keys",
                "delegates",
                "events",
                "mail_tokens",
                "handoffs",
                "shared_sessions",
                "shared_turns",
                "identity_provider",
                "identity_links",
                "login_attempts",
                "login_tokens",
                "dispatch_limits",
                "dispatch_state",
                "event_hashes",
                "enrollment_invites",
                "knowledge_packages",
                "knowledge_revisions",
                "knowledge_copies",
                "consultations",
                "knowledge_turns",
                "question_listeners",
                "question_pauses",
            ):
                if not self.db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
                ).fetchone():
                    raise RuntimeError(f"Incomplete registry, missing table {table}")

    def record(
        self,
        action: str,
        address: str | None = None,
        *,
        subject: str | None = None,
        request_id: str | None = None,
        session: str | None = None,
    ) -> None:
        if not self.db.in_transaction:
            raise RuntimeError("Audit events must be part of the action transaction")
        result = self.db.execute(
            """INSERT INTO events(actor,action,address,subject,request_id,session,device)
               VALUES(?,?,?,?,?,?,?)""",
            (self.principal, action, address, subject, request_id, session, self.device),
        )
        ledger.append_event(self.db, result.lastrowid)

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            # A grant may have been revoked while the request waited for SQLite.
            if self.check_access:
                self.check_access()
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.rollback()
            raise

    def register(self, address: str, role: str) -> dict:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}(/[a-z0-9][a-z0-9_-]{0,31}){2}", address):
            raise ValueError("Use project/owner/name, up to 32 lowercase characters per component")
        role = string(role, "role", 160)
        project, owner, _ = address.split("/")
        with self.transaction():
            self.db.execute(
                "INSERT INTO agents VALUES(?,?,?,?,?) ON CONFLICT(address) DO NOTHING",
                (str(uuid4()), address, project, owner, role),
            )
            agent = self.agent(address)
            if agent["role"] != role:
                raise ValueError("This address already has a different role")
        return agent

    def agent(self, address: str) -> dict:
        row = self.db.execute("SELECT * FROM agents WHERE address=?", (address,)).fetchone()
        if not row:
            raise ValueError("Unknown agent address")
        return dict(row)

    def directory(self) -> list[dict]:
        return list(map(dict, self.db.execute("SELECT * FROM agents ORDER BY address")))

    def bind(self, agent: str, session: str) -> None:
        string(session, "OMP session ID", 160)
        with self.transaction():
            self.db.execute("INSERT OR IGNORE INTO sessions VALUES(?,?)", (session, agent))
            if (
                self.db.execute("SELECT agent FROM sessions WHERE id=?", (session,)).fetchone()[0]
                != agent
            ):
                raise ValueError("Session already belongs to a different agent")

    def _relay(self, row: sqlite3.Row) -> Workspace:
        # Each request is one private, two-participant Relay conversation.
        directory = self.root / row["id"]
        if not directory.exists():
            peers = {
                row["sender"]: PeerSpec(allowed=(row["recipient"],)),
                row["recipient"]: PeerSpec(allowed=(row["sender"],)),
            }
            with TemporaryDirectory(dir=self.root) as temp:
                staging = Path(temp) / "relay"
                Workspace.create(staging, peers, conversation_id=row["id"])
                staging.rename(directory)
        return Workspace(directory)

    def deliver_pending(self, request_id: str) -> None:
        # Persist intent first. Stable Relay keys close the crash window between the two stores.
        with self.transaction():
            row = self.db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
            if row["state"] not in ("sending", "replying"):
                return
            relay = self._relay(row)
            if row["state"] == "sending":
                msg = relay.client(row["sender"]).send(
                    row["recipient"], row["pending_text"], idempotency_key="question"
                )
                self.db.execute(
                    "UPDATE requests SET state='requested',question_id=?,pending_text=NULL WHERE id=?",
                    (msg["id"], request_id),
                )
            else:
                msg = relay.client(row["recipient"]).send(
                    row["sender"],
                    row["pending_text"],
                    idempotency_key="reply",
                    reply_to=row["question_id"],
                    final=True,
                )
                self.db.execute(
                    "UPDATE requests SET state='answered',reply_id=?,pending_text=NULL WHERE id=?",
                    (msg["id"], request_id),
                )

    def _thread(self, row: sqlite3.Row, *, unavailable: bool = False) -> dict:
        agents = self.db.execute(
            "SELECT id,address FROM agents WHERE id IN (?,?)", (row["sender"], row["recipient"])
        ).fetchall()
        addresses = {a["id"]: a["address"] for a in agents}
        messages = (
            Workspace(self.root / row["id"]).messages()
            if row["question_id"] and not unavailable
            else []
        )
        expected = {key for key in (row["question_id"], row["reply_id"]) if key}
        if not unavailable and not expected.issubset({msg["id"] for msg in messages}):
            raise ValueError("Referenced mail is missing from the Relay conversation")
        return {
            "id": row["id"],
            "state": row["state"],
            "mail_unavailable": unavailable,
            "requester": addresses[row["sender"]],
            "reviewer": addresses[row["recipient"]],
            "sponsor": row["sponsor"],
            "requested_by": row["requested_by"],
            "accepted_by": row["accepted_by"],
            "assigned_to": row["assigned_to"],
            "sender_session": row["sender_session"],
            "reviewer_session": row["reviewer_session"],
            "accepted_at": row["accepted_at"],
            "messages": [
                {
                    "sender": addresses[m["sender"]],
                    "text": m["text"],
                    "id": m["id"],
                    "reply_to": m["reply_to"],
                }
                for m in messages
                if m["id"] in (row["question_id"], row["reply_id"])
            ],
        }

    def request(self, address: str, session: str, to: str, body: str, key: str) -> dict:
        actor, peer = self.agent(address), self.agent(to)
        if actor["id"] == peer["id"]:
            raise ValueError("Select a different agent")
        body, key = string(body, "question", 4000), string(key, "request key", 100)
        self.bind(actor["id"], session)
        with self.transaction():
            row = self.db.execute(
                "SELECT * FROM requests WHERE sender=? AND client_key=?", (actor["id"], key)
            ).fetchone()
            if row:
                prior = (
                    row["pending_text"]
                    if row["state"] == "sending"
                    else self._thread(row)["messages"][0]["text"]
                )
                if (
                    prior != body
                    or row["recipient"] != peer["id"]
                    or row["sender_session"] != session
                ):
                    raise ValueError("Request key already used for a different request")
                request_id = row["id"]
            else:
                if self.accepts_mail and not self.accepts_mail(peer["id"]):
                    raise PermissionError("Recipient unavailable")
                request_id = str(uuid4())
                self.db.execute(
                    """INSERT INTO requests(id,sender,recipient,client_key,sender_session,state,pending_text,requested_by)
                                  VALUES(?,?,?,?,?,'sending',?,?)""",
                    (request_id, actor["id"], peer["id"], key, session, body, self.principal),
                )
                self.record("request", address, request_id=request_id, session=session)
        return self.thread(address, request_id)

    def thread(self, address: str, request_id: str) -> dict:
        actor = self.agent(address)["id"]
        row = self.db.execute(
            "SELECT * FROM requests WHERE id=? AND ? IN (sender,recipient)", (request_id, actor)
        ).fetchone()
        if not row:
            raise ValueError("Thread unavailable to this agent")
        return self._read(row)

    def _read(self, row: sqlite3.Row) -> dict:
        if row["state"] in ("sending", "replying"):
            self.deliver_pending(row["id"])
            row = self.db.execute("SELECT * FROM requests WHERE id=?", (row["id"],)).fetchone()
        return self._thread(row)

    def reviews(self, address: str | None = None, *, incoming: bool = False) -> list[dict]:
        if address:
            actor = self.agent(address)["id"]
            clause = "recipient=? AND state!='answered'" if incoming else "? IN (sender,recipient)"
            cursor = self.db.execute(
                f"SELECT * FROM requests WHERE {clause} ORDER BY rowid DESC", (actor,)
            )
        else:
            cursor = self.db.execute("SELECT * FROM requests ORDER BY rowid DESC")
        result = []
        for row in cursor.fetchall():
            try:
                item = self._read(row)
            except (OSError, sqlite3.Error, ValueError):
                item = self._thread(row, unavailable=True)
            if not incoming or item["state"] != "answered":
                result.append(item)
        return result

    def respond(
        self, address: str, session: str, request_id: str, reply: str | None = None
    ) -> dict:
        actor = self.agent(address)
        self.bind(actor["id"], session)
        pending = self.db.execute(
            "SELECT state FROM requests WHERE id=? AND recipient=?", (request_id, actor["id"])
        ).fetchone()
        if pending and pending["state"] in ("sending", "replying"):
            self.deliver_pending(request_id)
        if reply is not None:
            reply = string(reply, "reply", 4000)
        with self.transaction():
            row = self.db.execute(
                "SELECT * FROM requests WHERE id=? AND recipient=?", (request_id, actor["id"])
            ).fetchone()
            if not row:
                raise ValueError("Only the addressed reviewer can accept or answer")
            if row["assigned_to"] and row["assigned_to"] != self.principal:
                raise PermissionError("Another person is assigned to this request")
            if row["reviewer_session"] and row["reviewer_session"] != session:
                raise ValueError("Request already accepted in another session")
            if reply is None:
                if row["state"] == "requested":
                    self._relay(row).client(actor["id"]).ack(row["question_id"])
                    self.db.execute(
                        """UPDATE requests SET state='accepted',reviewer_session=?,sponsor=?,accepted_by=?,
                                      accepted_at=CURRENT_TIMESTAMP WHERE id=?""",
                        (session, self.principal or actor["owner"], self.principal, request_id),
                    )
                    self.record("accept", address, request_id=request_id, session=session)
                elif row["state"] not in ("accepted", "answered"):
                    raise ValueError("Request delivery is still pending")
            elif row["state"] == "answered":
                if self._thread(row)["messages"][-1]["text"] != reply:
                    raise ValueError("Request already has a different reply")
            elif row["state"] == "replying":
                if row["pending_text"] != reply:
                    raise ValueError("A different reply is pending")
            elif row["state"] != "accepted":
                raise ValueError("Accept the request in this session before replying")
            else:
                self.db.execute(
                    "UPDATE requests SET state='replying',pending_text=? WHERE id=?",
                    (reply, request_id),
                )
                self.record("reply", address, request_id=request_id, session=session)
        return self.thread(address, request_id)
