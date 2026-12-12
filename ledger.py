"""Chain action metadata in the registry and check it against a retained checkpoint."""

import argparse
import hashlib
import json
import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from station import Station

GENESIS = hashlib.sha256(b"MedinaStation/events/v1").hexdigest()
FIELDS = "seq,at,actor,action,address,subject,request_id,session,device"


def _entry(row: sqlite3.Row, previous: str) -> dict:
    if not isinstance(previous, str) or not re.fullmatch("[0-9a-f]{64}", previous):
        raise ValueError("Invalid previous audit digest")
    event = {field: row[field] for field in FIELDS.split(",")}
    if any(
        value is not None and not isinstance(value, str)
        for key, value in event.items()
        if key != "seq"
    ):
        raise ValueError(f"Invalid audit metadata at sequence {event['seq']}")
    # Client-chosen session labels may contain private text.
    session = event.pop("session")
    event["session_sha256"] = (
        hashlib.sha256(session.encode()).hexdigest() if session is not None else None
    )
    event["previous"] = previous
    encoded = json.dumps(event, sort_keys=True, separators=(",", ":")).encode()
    event["digest"] = hashlib.sha256(encoded).hexdigest()
    return event


def migrate(db: sqlite3.Connection) -> None:
    """Baseline existing metadata in the same transaction as the schema upgrade."""
    db.execute("""CREATE TABLE event_hashes (
        seq INTEGER PRIMARY KEY REFERENCES events(seq), digest TEXT NOT NULL)""")
    previous = GENESIS
    rows = db.execute(f"SELECT {FIELDS} FROM events ORDER BY seq")
    for seq, row in enumerate(rows, 1):
        if row["seq"] != seq:
            raise ValueError(f"Gap in audit history at sequence {seq}")
        previous = _entry(row, previous)["digest"]
        db.execute("INSERT INTO event_hashes VALUES(?,?)", (seq, previous))


def _anchor(db: sqlite3.Connection, seq: int) -> str:
    if seq == 0:
        return GENESIS
    row = db.execute(
        "SELECT digest FROM events JOIN event_hashes USING(seq) WHERE seq=?", (seq,)
    ).fetchone()
    if not row:
        raise ValueError(f"Missing audit record at sequence {seq}")
    return row[0]


def append_event(db: sqlite3.Connection, seq: int) -> None:
    if not db.in_transaction:
        raise RuntimeError("Audit records require the event transaction")
    row = db.execute(f"SELECT {FIELDS} FROM events WHERE seq=?", (seq,)).fetchone()
    entry = _entry(row, _anchor(db, seq - 1))
    db.execute("INSERT INTO event_hashes VALUES(?,?)", (seq, entry["digest"]))


def _checked(db: sqlite3.Connection, after: int, limit: int) -> Iterator[dict]:
    previous = _anchor(db, after)
    rows = db.execute(
        f"""SELECT {FIELDS},digest FROM events LEFT JOIN event_hashes USING(seq)
            WHERE seq>? ORDER BY seq LIMIT ?""",
        (after, limit),
    )
    last = after
    for row in rows:
        last += 1
        entry = _entry(row, previous)
        if row["seq"] != last or entry["digest"] != row["digest"]:
            raise ValueError(f"Audit mismatch at sequence {last}")
        previous = entry["digest"]
        yield entry
    if (
        last - after != limit
        and db.execute("SELECT 1 FROM event_hashes WHERE seq>? LIMIT 1", (last,)).fetchone()
    ):
        raise ValueError(f"Missing audit event at sequence {last + 1}")


def verify(db: sqlite3.Connection, expected: dict | None = None) -> dict:
    """Scan an entire snapshot. An older checkpoint must match its exact prefix."""
    seq, digest = 0, GENESIS
    if expected is not None and (
        not isinstance(expected, dict)
        or set(expected) != {"seq", "version", "digest"}
        or type(expected["version"]) is not int
        or expected["version"] != 1
        or type(expected["seq"]) is not int
        or expected["seq"] < 0
        or not isinstance(expected["digest"], str)
        or not re.fullmatch("[0-9a-f]{64}", expected["digest"])
    ):
        raise ValueError("Invalid audit checkpoint")
    for event in _checked(db, 0, -1):
        seq, digest = event["seq"], event["digest"]
    if db.execute("SELECT count(*) FROM event_hashes").fetchone()[0] != seq:
        raise ValueError("Unexpected audit digest count")
    if expected is not None:
        if expected["seq"] > seq:
            raise ValueError("Audit history ends before the trusted checkpoint")
        if _anchor(db, expected["seq"]) != expected["digest"]:
            raise ValueError("Audit history conflicts with the trusted checkpoint")
    return {"version": 1, "seq": seq, "digest": digest}


def add_commands(sub: argparse._SubParsersAction) -> None:
    check = sub.add_parser(
        "audit-verify", help="check all action metadata and an optional checkpoint"
    )
    check.add_argument("--against", type=Path, metavar="CHECKPOINT_FILE")
    sub.add_parser("audit-checkpoint", help="verify the audit history and print its current digest")
    export = sub.add_parser("audit-export", help="print one page of audit metadata as JSON lines")
    export.add_argument("--after", type=int, default=0, metavar="SEQ")
    export.add_argument("--limit", type=int, default=100, metavar="N")


def load_checkpoint(path: Path) -> dict:
    with path.open("rb") as source:
        raw = source.read(4097)
    if len(raw) > 4096:
        raise ValueError("Invalid audit checkpoint")
    try:
        expected = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid audit checkpoint") from exc
    if not isinstance(expected, dict) or not expected:
        raise ValueError("Invalid audit checkpoint")
    return expected


def run_command(s: "Station", args: argparse.Namespace) -> None:
    expected = None
    if args.cmd == "audit-verify" and args.against is not None:
        expected = load_checkpoint(args.against)

    # Hold a consistent read snapshot only while checking data. A slow pipe can wait.
    with s.db:
        s.db.execute("BEGIN")
        if args.cmd == "audit-export":
            if not 0 <= args.after < 2**63 or not 1 <= args.limit <= 1000:
                raise ValueError("Use a non-negative SQLite sequence and a limit of 1 to 1000")
            results = list(_checked(s.db, args.after, args.limit))
        else:
            checkpoint = verify(s.db, expected)
            results = [
                dict(checkpoint, verified=True) if args.cmd == "audit-verify" else checkpoint
            ]
    for result in results:
        print(json.dumps(result, sort_keys=True))
