"""Reviewed, versioned knowledge shared by active members of one station."""

import hashlib
import re
import sqlite3
from uuid import uuid4

from station import Station

OPERATIONS = frozenset(
    {
        "kb_find",
        "kb_read",
        "kb_propose",
        "kb_review",
        "kb_draft",
        "kb_publish",
        "kb_reject",
        "kb_history",
        "kb_version",
        "kb_restore",
        "kb_withdraw",
    }
)


def migrate(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE knowledge_packages (
        id TEXT PRIMARY KEY, agent TEXT NOT NULL REFERENCES agents(id),
        head INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE TABLE knowledge_revisions (
        id TEXT NOT NULL REFERENCES knowledge_packages(id),
        revision INTEGER NOT NULL, base INTEGER NOT NULL, restored_from INTEGER,
        author TEXT NOT NULL REFERENCES people(handle),
        title TEXT NOT NULL, body TEXT NOT NULL, hash TEXT NOT NULL,
        source TEXT NOT NULL, source_hash TEXT,
        state TEXT NOT NULL CHECK(state IN
            ('draft','published','withdrawn','superseded','rejected','stale')),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        published_at TEXT, expires_at TEXT,
        PRIMARY KEY(id, revision))""")
    db.execute("CREATE INDEX knowledge_by_agent ON knowledge_packages(agent)")
    db.execute("CREATE INDEX knowledge_by_state ON knowledge_revisions(state,expires_at)")


def plain(value: str, label: str, limit: int) -> str:
    """Preserve exact reviewed text, including whitespace and selection offsets."""
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label} must contain 1–{limit} characters")
    if any(not c.isprintable() and c not in "\n\t" for c in value):
        raise ValueError(f"Unsupported character in {label}")
    return value


def _line(value: str, label: str, limit: int) -> str:
    result = plain(value, label, limit)
    if not result.isprintable():
        raise ValueError(f"{label} must be a single line")
    return result.strip()


def _number(value: str, label: str, low: int = 1, high: int = 2**31 - 1) -> int:
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"0|[1-9][0-9]{0,9}", value)
        or not low <= int(value) <= high
    ):
        raise ValueError(f"Invalid {label}")
    return int(value)


# A published package can outlive the author's workstation login. Suspension or a
# newly required identity link still removes it from team results immediately.
_ACTIVE = """
    SELECT p.handle FROM people p JOIN identity_provider policy ON policy.id=1
    LEFT JOIN identity_links i ON i.person=p.handle
    WHERE p.disabled=0 AND coalesce(i.suspended,0)=0
      AND (policy.config IS NULL OR i.issuer=json_extract(policy.config,'$.issuer'))
"""


def active(s: Station, person: str) -> bool:
    return s.db.execute(_ACTIVE + " AND p.handle=?", (person,)).fetchone() is not None


_METADATA = """
    r.id, r.revision, p.agent, a.owner, r.author, r.title, r.source, r.source_hash,
    r.hash, r.created_at, r.published_at, r.expires_at,
    CASE WHEN r.state='published' AND r.expires_at<=CURRENT_TIMESTAMP
         THEN 'expired' ELSE r.state END AS state
"""
_ROWS = """
    FROM knowledge_packages p JOIN agents a ON a.id=p.agent
    JOIN knowledge_revisions r ON r.id=p.id
"""
_VISIBLE = f"""
    {_ROWS}
    WHERE r.revision=p.head AND r.state='published' AND r.expires_at>CURRENT_TIMESTAMP
      AND a.owner IN ({_ACTIVE}) AND r.author IN ({_ACTIVE})
"""
_PRIVATE = ", r.base, r.restored_from, p.head"


def current(s: Station, id: str) -> dict:
    """Get exactly the currently approved, unexpired team version."""
    row = s.db.execute(f"SELECT {_METADATA},r.body {_VISIBLE} AND p.id=?", (id,)).fetchone()
    if not row:
        raise PermissionError("Package unavailable")
    return dict(row)


def _listing(s: Station, actor: dict, op: str, args: dict) -> list[dict]:
    limit = _number(args.get("limit", "50"), "limit", high=100)
    offset = _number(args.get("offset", "0"), "offset", low=0)
    if op == "kb_find":
        term = _line(args["q"], "Search", 140) if args.get("q") else ""
        sql = f"""SELECT {_METADATA},
            EXISTS(SELECT 1 FROM knowledge_copies k
                   WHERE k.package=p.id AND k.revision=p.head) AS copy_enabled
            {_VISIBLE}
            AND (instr(lower(r.title),lower(?)) OR instr(lower(r.source),lower(?))
                OR instr(lower(a.owner),lower(?)) OR instr(lower(r.body),lower(?)))
            ORDER BY r.title COLLATE NOCASE, r.id"""
        params = (term,) * 4
    elif op == "kb_review":
        sql = f"""SELECT {_METADATA} {_PRIVATE} {_ROWS}
            WHERE p.agent=? AND r.state='draft'
            ORDER BY r.created_at,r.id,r.revision"""
        params = (actor["id"],)
    else:
        sql = f"""SELECT {_METADATA} {_PRIVATE} {_ROWS}
            WHERE p.agent=? AND p.id=? ORDER BY r.revision DESC"""
        params = (actor["id"], args["id"])
    return list(map(dict, s.db.execute(sql + " LIMIT ? OFFSET ?", (*params, limit, offset))))


def _owned(s: Station, actor: dict, id: str, revision: int) -> dict:
    row = s.db.execute(
        f"""SELECT {_METADATA} {_PRIVATE},r.body {_ROWS}
            WHERE p.agent=? AND p.id=? AND r.revision=?""",
        (actor["id"], id, revision),
    ).fetchone()
    if not row:
        raise PermissionError("Package unavailable")
    return dict(row)


def _propose(s: Station, actor: dict, args: dict, restored: dict | None = None) -> dict:
    base = _number(args["base"], "base revision", low=0)
    source = restored if restored is not None else args
    title = _line(source["title"], "Title", 140)
    body = plain(source["body"], "Body", 6000)
    if len(body.encode()) > 12000:
        raise ValueError("Body exceeds 12000 bytes")
    citation = _line(source["source"], "Source", 250)
    source_hash = source.get("source_hash")
    if source_hash is not None and not re.fullmatch(r"[0-9a-f]{64}", source_hash):
        raise ValueError("Invalid source hash")
    if "id" in args:
        id = args["id"]
        package = s.db.execute(
            "SELECT agent,head FROM knowledge_packages WHERE id=?", (id,)
        ).fetchone()
        if not package:
            raise PermissionError("Package unavailable")
        if package["agent"] != actor["id"]:
            current(s, id)
        if not base or package["head"] != base:
            raise ValueError("Package changed. Check the latest revision.")
    else:
        if base:
            raise ValueError("New packages require base 0")
        id = str(uuid4())
        s.db.execute("INSERT INTO knowledge_packages(id,agent) VALUES(?,?)", (id, actor["id"]))
    revision = s.db.execute(
        "SELECT coalesce(max(revision),0)+1 FROM knowledge_revisions WHERE id=?", (id,)
    ).fetchone()[0]
    s.db.execute(
        """INSERT INTO knowledge_revisions
            (id,revision,base,restored_from,author,title,body,hash,source,source_hash,state)
            VALUES(?,?,?,?,?,?,?,?,?,?,'draft')""",
        (
            id,
            revision,
            base,
            restored["revision"] if restored else None,
            restored["author"] if restored else actor["owner"],
            title,
            body,
            hashlib.sha256(body.encode()).hexdigest(),
            citation,
            source_hash,
        ),
    )
    s.record(
        "kb_restore" if restored else "kb_propose",
        actor["address"],
        request_id=id,
        subject=str(revision),
    )
    # The submitter can see the text they just sent, never another pending revision.
    return dict(
        s.db.execute(
            f"SELECT {_METADATA},r.body {_ROWS} WHERE p.id=? AND r.revision=?", (id, revision)
        ).fetchone()
    )


def call(s: Station, actor: dict, op: str, args: dict) -> dict | list[dict]:
    """Dispatch after authentication, inside the host's access-checked writer lock."""
    if not s.db.in_transaction:
        raise RuntimeError("Package access requires a transaction")
    if (
        actor.get("access") != "owner"
        or actor["owner"] != s.principal
        or actor["principal"] != s.principal
        or not active(s, actor["owner"])
    ):
        raise PermissionError("Use your own named agent")
    if op in ("kb_find", "kb_history", "kb_review"):
        return _listing(s, actor, op, args)
    if op == "kb_read":
        version = current(s, args["id"])
        if "revision" in args and version["revision"] != _number(args["revision"], "revision"):
            raise ValueError("Package changed. Check the latest revision.")
        return version
    if op == "kb_propose":
        return _propose(s, actor, args)
    id, revision = args["id"], _number(args["revision"], "revision")
    row = _owned(s, actor, id, revision)
    if op == "kb_version":
        if row["published_at"] is None:
            raise ValueError("Choose a previously published revision")
        return row
    if op == "kb_restore":
        if row["published_at"] is None or not active(s, row["author"]):
            raise ValueError("Restore a previously approved revision with an active author")
        return _propose(s, actor, args, row)

    if op == "kb_withdraw":
        if row["head"] != revision or row["state"] not in ("published", "expired"):
            raise ValueError("Only the latest publication can be withdrawn")
        s.db.execute(
            "UPDATE knowledge_revisions SET state='withdrawn' WHERE id=? AND revision=?",
            (id, revision),
        )
    else:
        if row["state"] != "draft" or row["base"] != row["head"]:
            raise ValueError("Choose a pending revision based on the current package")
        if op == "kb_draft":
            return row
        if op == "kb_reject":
            s.db.execute(
                "UPDATE knowledge_revisions SET state='rejected' WHERE id=? AND revision=?",
                (id, revision),
            )
        elif op == "kb_publish":
            if not active(s, row["author"]):
                raise PermissionError("Author unavailable")
            # An owner can restore a withdrawn contribution. A peer editing the
            # current version must still have access when it is approved.
            if row["author"] != actor["owner"] and row["restored_from"] is None:
                current(s, id)
            days = _number(args.get("ttl_days", "7"), "duration in days", high=90)
            s.db.execute(
                "UPDATE knowledge_revisions SET state='superseded' WHERE id=? AND state='published'",
                (id,),
            )
            s.db.execute(
                """UPDATE knowledge_revisions SET state='published',published_at=CURRENT_TIMESTAMP,
                    expires_at=datetime('now',?) WHERE id=? AND revision=?""",
                (f"+{days} days", id, revision),
            )
            s.db.execute("UPDATE knowledge_packages SET head=? WHERE id=?", (revision, id))
        else:
            raise ValueError("Unknown package operation")
    if op in ("kb_publish", "kb_withdraw"):
        s.db.execute(
            "UPDATE knowledge_revisions SET state='stale' WHERE id=? AND state='draft'", (id,)
        )
    s.record(op, actor["address"], request_id=id, subject=str(revision))
    return _owned(s, actor, id, revision)
