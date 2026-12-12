"""Opt-in private question receivers. A login alone never implies availability."""

import sqlite3
from uuid import uuid4

import knowledge
from station import Station, string

OPERATIONS = {"qa_listen", "qa_leave", "qa_pause", "qa_resume", "qa_status"}


def migrate(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE question_pauses (
        agent TEXT PRIMARY KEY REFERENCES agents(id))""")
    db.execute("""CREATE TABLE question_listeners (
        id TEXT PRIMARY KEY, agent TEXT NOT NULL REFERENCES agents(id),
        device TEXT NOT NULL REFERENCES person_keys(device) ON DELETE CASCADE,
        login_digest TEXT REFERENCES login_tokens(digest) ON DELETE CASCADE,
        expires INTEGER NOT NULL)""")
    db.execute("CREATE INDEX listeners_by_agent ON question_listeners(agent,expires)")


# Legacy agent keys remain usable only on key-only registries.
_MAILBOXES = f"""
    SELECT a.* FROM agents a WHERE a.owner IN ({knowledge._ACTIVE})
    OR (EXISTS (SELECT 1 FROM identity_provider WHERE id=1 AND config IS NULL)
        AND EXISTS (SELECT 1 FROM client_keys k WHERE k.address=a.address)
        AND NOT EXISTS (SELECT 1 FROM people p WHERE p.handle=a.owner AND p.disabled=1))
"""
_STATE = """
    CASE WHEN EXISTS (SELECT 1 FROM question_pauses q WHERE q.agent=a.id)
         THEN 'paused'
         WHEN EXISTS (
           SELECT 1 FROM question_listeners r JOIN identity_provider p ON p.id=1
           LEFT JOIN login_tokens l ON l.digest=r.login_digest AND l.device=r.device
           WHERE r.agent=a.id AND r.expires>unixepoch()
             AND (p.config IS NULL OR l.expires>unixepoch()))
         THEN 'listening' ELSE 'queue_only' END
"""


def accepts_mail(s: Station, agent: str) -> bool:
    return s.db.execute(f"SELECT 1 FROM ({_MAILBOXES}) WHERE id=?", (agent,)).fetchone() is not None


def directory(s: Station, args: dict, *, named: bool) -> list[dict]:
    if set(args) - {"q", "listening"} or args.get("listening", "0") not in ("0", "1"):
        raise ValueError("Invalid directory filter")
    term = string(args["q"], "search", 140).casefold() if "q" in args else ""
    listening = args.get("listening") == "1"
    if listening and not named:
        raise PermissionError("Use an owned agent on a named workstation")
    extra = f", {_STATE} AS availability" if named else ""
    sql = f"SELECT a.*{extra} FROM ({_MAILBOXES}) a"
    if listening:
        sql = f"SELECT * FROM ({sql}) WHERE availability='listening'"
    return [
        dict(row)
        for row in s.db.execute(sql + " ORDER BY address")
        if not term or term in row["address"] or term in row["role"].casefold()
    ]


def states(s: Station, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    return dict(
        s.db.execute(
            f"SELECT a.id, {_STATE} FROM agents a WHERE a.id IN ({placeholders})", tuple(ids)
        )
    )


def call(s: Station, actor: dict, op: str, args: dict) -> dict:
    if set(args) - ({"listener"} if op in ("qa_listen", "qa_leave") else set()):
        raise ValueError("Unexpected receiver option")
    agent = actor["id"]
    if op == "qa_pause":
        if s.db.execute("INSERT OR IGNORE INTO question_pauses VALUES(?)", (agent,)).rowcount:
            s.record(op, actor["address"])
        s.db.execute("DELETE FROM question_listeners WHERE agent=?", (agent,))
    elif op == "qa_resume":
        if s.db.execute("DELETE FROM question_pauses WHERE agent=?", (agent,)).rowcount:
            s.record(op, actor["address"])
    elif op == "qa_leave":
        s.db.execute(
            "DELETE FROM question_listeners WHERE id=? AND agent=? AND device=?",
            (args["listener"], agent, s.device),
        )

    state = states(s, {agent})[agent]
    result = {"address": actor["address"], "availability": state}
    if op != "qa_listen" or state == "paused":
        return result

    # A stale pane must never silently resume after pause, revocation or a new login.
    s.db.execute("DELETE FROM question_listeners WHERE expires<=unixepoch()")
    if "listener" in args:
        listener = args["listener"]
        if not s.db.execute(
            """UPDATE question_listeners SET expires=unixepoch()+60
               WHERE id=? AND agent=? AND device=? AND expires>unixepoch()
               AND login_digest IS (SELECT digest FROM login_tokens WHERE device=?)""",
            (listener, agent, s.device, s.device),
        ).rowcount:
            raise PermissionError("Receiver expired. Start consult listen again.")
    else:
        listener = str(uuid4())
        s.db.execute(
            """INSERT INTO question_listeners VALUES(?,?,?,
               (SELECT digest FROM login_tokens WHERE device=?),unixepoch()+60)""",
            (listener, agent, s.device, s.device),
        )
    result.update(availability="listening", listener=listener, **pending(s, agent))
    return result


def pending(s: Station, agent: str) -> dict:
    """Return bounded receipt metadata without reading questions or answers."""
    rows = s.db.execute(
        f"""
        WITH active AS ({knowledge._ACTIVE}),
             publications AS (SELECT p.id,p.head,p.agent {knowledge._VISIBLE})
        SELECT c.id, c.expires_at, count(*) OVER () AS total
        FROM consultations c JOIN agents a ON a.id=c.requester
        JOIN publications p ON p.id=c.package AND p.head=c.revision AND p.agent=c.recipient
        WHERE c.recipient=? AND c.state='queued' AND c.expires_at>CURRENT_TIMESTAMP
          AND a.owner IN active ORDER BY c.expires_at,c.id LIMIT 10
    """,
        (agent,),
    ).fetchall()
    return {
        "pending": rows[0]["total"] if rows else 0,
        "items": [{"id": row["id"], "expires_at": row["expires_at"]} for row in rows],
    }
