"""Local account enrollment and hosted mailbox policy."""

import hashlib
import re
import secrets
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import knowledge
from station import Station, string


def checked_handle(handle: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", handle):
        raise ValueError("Expected a lowercase owner handle")
    return handle


def provision(
    root: Path, digest: str, *, person: str | None = None, address: str | None = None
) -> None:
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Expected a SHA-256 enrollment digest")
    if (person is None) == (address is None):
        raise ValueError("Choose one person or one agent")
    s = Station(root, initialize=False)
    with closing(s.db):
        s.upgrade()
        with s.transaction():
            s.db.execute("""CREATE TABLE IF NOT EXISTS client_keys (
                digest TEXT PRIMARY KEY, address TEXT NOT NULL REFERENCES agents(address))""")
            if person is not None:
                owner = checked_handle(person)
                if not s.db.execute("SELECT 1 FROM agents WHERE owner=?", (owner,)).fetchone():
                    raise ValueError("Register an agent for this owner first")
            else:
                owner = s.agent(address)["owner"]
            if s.db.execute(
                "SELECT 1 FROM people WHERE handle=? AND disabled=1", (owner,)
            ).fetchone():
                raise ValueError("Account is disabled")
            if s.db.execute(
                "SELECT 1 FROM identity_links WHERE person=? AND suspended=1", (owner,)
            ).fetchone():
                raise ValueError("Account is suspended")
            account = s.db.execute(
                "SELECT person FROM person_keys WHERE digest=?", (digest,)
            ).fetchone()
            agent = s.db.execute(
                "SELECT address FROM client_keys WHERE digest=?", (digest,)
            ).fetchone()
            if account or agent:
                if (account and account["person"] == person) or (
                    agent and agent["address"] == address
                ):
                    return
                raise ValueError("Credential already assigned")
            if person is not None:
                s.db.execute("INSERT OR IGNORE INTO people(handle) VALUES(?)", (person,))
                s.device = str(uuid4())
                s.db.execute("INSERT INTO person_keys VALUES(?,?,?)", (digest, person, s.device))
                s.record("enroll", subject=person)
            else:
                s.db.execute("INSERT INTO client_keys VALUES(?,?)", (digest, address))
                s.record("grant_agent_key", address)


def revoke(s: Station, digest: str) -> None:
    with s.transaction():
        account = s.db.execute(
            "DELETE FROM person_keys WHERE digest=? RETURNING person,device", (digest,)
        ).fetchone()
        agent = s.db.execute(
            "DELETE FROM client_keys WHERE digest=? RETURNING address", (digest,)
        ).fetchone()
        if account or agent:
            s.device = account["device"] if account else None
            s.record(
                "revoke_key",
                agent["address"] if agent else None,
                subject=account["person"] if account else None,
            )


def disable(s: Station, person: str) -> None:
    with s.transaction():
        if not s.db.execute(
            "SELECT 1 FROM agents WHERE owner=?", (checked_handle(person),)
        ).fetchone():
            raise ValueError("Unknown account")
        s.db.execute(
            "INSERT INTO people(handle,disabled) VALUES(?,1) ON CONFLICT(handle) DO UPDATE SET disabled=1",
            (person,),
        )
        s.db.execute(
            "DELETE FROM mail_tokens WHERE agent IN (SELECT id FROM agents WHERE owner=?)",
            (person,),
        )
        s.db.execute("DELETE FROM person_keys WHERE person=?", (person,))
        s.db.execute(
            "DELETE FROM client_keys WHERE address IN (SELECT address FROM agents WHERE owner=?)",
            (person,),
        )
        s.db.execute(
            "DELETE FROM delegates WHERE person=? OR agent IN (SELECT id FROM agents WHERE owner=?)",
            (person, person),
        )
        s.record("disable", subject=person)


MAILBOX_ACCESS = """
    FROM agents a JOIN people p ON p.handle=:person AND p.disabled=0
    JOIN people owner ON owner.handle=a.owner AND owner.disabled=0
    LEFT JOIN delegates d ON d.agent=a.id AND d.person=p.handle AND d.expires_at>CURRENT_TIMESTAMP
    WHERE (p.handle=a.owner OR d.person IS NOT NULL)
"""


def authorized(s: Station, person: str, address: str | None = None) -> list[dict]:
    rows = s.db.execute(
        f"""SELECT a.*, p.handle AS principal,
                   CASE WHEN a.owner=p.handle THEN 'owner' ELSE 'delegate' END AS access
            {MAILBOX_ACCESS} AND (:address IS NULL OR a.address=:address)
            ORDER BY a.address""",
        {"person": person, "address": address},
    )
    return [dict(row) for row in rows]


def issue_mail_token(
    s: Station, actor: dict, device: str | None, *, knowledge: bool = False
) -> dict:
    if not device:
        raise PermissionError("A named workstation is required")
    if knowledge and actor["access"] != "owner":
        raise PermissionError("Knowledge access requires a named owner")
    token = ("kb_" if knowledge else "mail_") + secrets.token_hex(32)
    with s.transaction():
        s.db.execute("DELETE FROM mail_tokens WHERE expires_at<=CURRENT_TIMESTAMP")
        s.db.execute(
            """INSERT INTO mail_tokens VALUES(?,?,?,min(coalesce(
               (SELECT datetime(expires,'unixepoch') FROM login_tokens WHERE device=?),
               datetime('now','+8 hours')),coalesce(
               (SELECT expires_at FROM delegates WHERE agent=? AND person=?),
               datetime('now','+8 hours'))))""",
            (
                hashlib.sha256(token.encode()).hexdigest(),
                device,
                actor["id"],
                device,
                actor["id"],
                actor["principal"],
            ),
        )
        s.record("open_knowledge" if knowledge else "open_omp", actor["address"])
    return {"token": token}


def authenticate(
    s: Station, digest: str, address: str | None, *, workload: bool = False
) -> tuple[dict, str | None]:
    if workload:
        key = s.db.execute(
            """SELECT k.device,k.person,a.address FROM mail_tokens m
               JOIN person_keys k ON m.device=k.device JOIN agents a ON a.id=m.agent
               WHERE m.digest=? AND m.expires_at>CURRENT_TIMESTAMP""",
            (digest,),
        ).fetchone()
        if not key:
            raise UnknownCredential("OMP credential expired or revoked. Reopen the session.")
        if address is not None and key["address"] != address:
            raise PermissionError("OMP credential belongs to another agent")
        actors = authorized(s, key["person"], key["address"])
        if not actors:
            raise PermissionError("Mailbox access expired or revoked")
        return actors[0], key["device"]
    key = s.db.execute(
        """SELECT person, device FROM person_keys JOIN people ON person=handle
           WHERE digest=? AND disabled=0""",
        (digest,),
    ).fetchone()
    if not key:
        legacy = s.db.execute(
            "SELECT address FROM client_keys WHERE digest=?", (digest,)
        ).fetchone()
        if not legacy:
            raise UnknownCredential("Unknown or revoked credential")
        if address is not None and address != legacy["address"]:
            raise PermissionError("Credential belongs to another agent")
        return dict(s.agent(legacy["address"]), principal=None, access="legacy"), None

    agents = authorized(s, key["person"], address)
    if address is None:
        agents = [agent for agent in agents if agent["access"] == "owner"]
        if len(agents) > 1:
            raise ValueError("Select an agent with --as project/owner/name")
    if not agents:
        raise PermissionError("No access to this agent")
    return agents[0], key["device"]


class UnknownCredential(Exception):
    pass


def delegation(s: Station, actor: dict, op: str, args: dict) -> list[dict] | dict:
    if actor["access"] != "owner":
        raise PermissionError("Only the named owner can manage delegates")
    if op == "delegates":
        rows = s.db.execute(
            "SELECT person, expires_at FROM delegates WHERE agent=? AND expires_at>CURRENT_TIMESTAMP ORDER BY person",
            (actor["id"],),
        )
        return [dict(row) for row in rows]
    person = checked_handle(args["person"])
    if actor["owner"] == person:
        raise ValueError("The owner already has access")
    with s.transaction():
        if op == "delegate":
            if not knowledge.active(s, person):
                raise ValueError("Delegate must have an active account")
            result = s.db.execute(
                """INSERT INTO delegates VALUES(?, ?, datetime('now', '+24 hours'))
                   ON CONFLICT(agent, person) DO UPDATE SET expires_at=excluded.expires_at
                   RETURNING expires_at""",
                (actor["id"], person),
            ).fetchone()
            expiry = result["expires_at"]
        else:
            s.db.execute("DELETE FROM delegates WHERE agent=? AND person=?", (actor["id"], person))
            s.db.execute(
                """DELETE FROM mail_tokens WHERE agent=?
                AND device IN (SELECT device FROM person_keys WHERE person=?)""",
                (actor["id"], person),
            )
            expiry = None
        s.record(op, actor["address"], subject=person)
    return {
        "address": actor["address"],
        "person": person,
        "active": bool(expiry),
        "expires_at": expiry,
    }


def handoff(s: Station, actor: dict, session: str, args: dict) -> dict:
    person, request_id = checked_handle(args["person"]), args["id"]
    address = actor["address"]
    if actor["access"] != "owner":
        raise PermissionError("Only the named owner can transfer a review")
    retry_key = string(args["request_key"], "handoff key", 100)
    with s.transaction():
        prior = s.db.execute(
            "SELECT request_id,person FROM handoffs WHERE agent=? AND retry_key=?",
            (actor["id"], retry_key),
        ).fetchone()
        if prior:
            if tuple(prior) != (request_id, person):
                raise ValueError("Handoff key already used for a different transfer")
            row = s.db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
            return s._thread(row)
        if not knowledge.active(s, person) or not authorized(s, person, address):
            raise PermissionError("Grant the recipient access before handing off")
        row = s.db.execute(
            "SELECT * FROM requests WHERE id=? AND recipient=?", (request_id, actor["id"])
        ).fetchone()
        if not row:
            raise PermissionError("This agent is not the reviewer")
        if row["state"] != "accepted" and not (row["state"] == "requested" and row["assigned_to"]):
            raise ValueError("Only an accepted review or a pending handoff can be transferred")
        s.db.execute(
            """UPDATE requests SET state='requested', assigned_to=?, accepted_by=NULL,
               reviewer_session=NULL, accepted_at=NULL, sponsor=NULL WHERE id=?""",
            (person, request_id),
        )
        s.db.execute(
            "INSERT INTO handoffs VALUES(?,?,?,?)", (actor["id"], retry_key, request_id, person)
        )
        s.record("handoff", address, subject=person, request_id=request_id, session=session)
    return s.thread(address, request_id)
