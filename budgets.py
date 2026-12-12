"""Host-local policy for admitting new shared OMP turns."""

import argparse
import json
import sqlite3
from datetime import date

from station import Station
from usage import (
    COUNTERS,
    HOSTED_TURNS,
    knowledge_usage,
    measured_counts,
    project_usage,
)


class BudgetExceeded(Exception):
    pass


def migrate(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE dispatch_limits (
        scope TEXT NOT NULL CHECK(scope IN ('person','project')), name TEXT NOT NULL,
        turns INTEGER CHECK(turns>=0), tokens INTEGER CHECK(tokens>=0),
        CHECK(turns IS NOT NULL OR tokens IS NOT NULL), PRIMARY KEY(scope,name))""")
    db.execute("""CREATE TABLE dispatch_state (
        id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER NOT NULL CHECK(paused IN (0,1)))""")
    db.execute("INSERT INTO dispatch_state VALUES(1,0)")
    db.execute("CREATE INDEX turns_by_day ON shared_turns(created_at)")


def _paused(s: Station) -> bool:
    state = s.db.execute("SELECT paused FROM dispatch_state WHERE id=1").fetchone()
    return not state or bool(state[0])


def _status(s: Station, limit: sqlite3.Row, day: str) -> dict:
    column = "sponsor" if limit["scope"] == "person" else "project"
    rows = s.db.execute(
        f"SELECT status,usage FROM {HOSTED_TURNS} WHERE {column}=? AND created_at BETWEEN ? AND ?",
        (limit["name"], day, day + " 23:59:59"),
    )
    accepted = measured = running = missing = 0
    has_counts = False
    for row in rows:
        accepted += 1
        if row["status"] == "running":
            running += 1
            continue
        counts = measured_counts(row["usage"]) if row["status"] == "complete" else {}
        if counts:
            has_counts = True
            measured += sum(counts.values())
        if len(counts) != len(COUNTERS):
            missing += 1

    reason = None
    if limit["turns"] is not None and accepted >= limit["turns"]:
        reason = "daily turn limit reached"
    elif limit["tokens"] is not None:
        if running:
            reason = "waiting for token usage"
        elif missing:
            reason = "incomplete token usage"
        elif measured >= limit["tokens"]:
            reason = "daily token threshold reached"
    return {
        **dict(limit),
        "accepted": accepted,
        "running": running,
        "incomplete": missing,
        "measured_tokens": measured if has_counts or not accepted else None,
        "blocked": reason,
    }


def check_dispatch(s: Station, address: str) -> str:
    """Run after deduplication, under the same writer lock as the turn insert."""
    if not s.db.in_transaction or not s.principal:
        raise RuntimeError("Budget checks require an authenticated turn transaction")
    if _paused(s):
        raise BudgetExceeded("The host has paused new turns")
    # Exhaust both rows before raising. A retained cursor can block the next writer.
    limits = s.db.execute(
        """SELECT * FROM dispatch_limits WHERE (scope='person' AND name=?)
           OR (scope='project' AND name=?)""",
        (s.principal, address.split("/")[0]),
    ).fetchall()
    accepted_at = s.db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
    for limit in limits:
        if reason := _status(s, limit, accepted_at[:10])["blocked"]:
            raise BudgetExceeded(f"{limit['scope'].capitalize()} {reason}")
    return accepted_at


def add_commands(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("budget", help="manage daily UTC limits on chat and knowledge turns")
    actions = parser.add_subparsers(dest="action", required=True)
    set_limit = actions.add_parser("set", help="replace a person or project limit")
    set_limit.add_argument("--turns", type=int, help="maximum new turns per UTC day")
    set_limit.add_argument("--tokens", type=int, help="stop new turns at this measured threshold")
    clear = actions.add_parser("clear", help="remove a limit")
    for command in (set_limit, clear):
        scope = command.add_mutually_exclusive_group(required=True)
        scope.add_argument("--person", metavar="HANDLE")
        scope.add_argument("--project", metavar="PROJECT")
    actions.add_parser("pause", help="pause new hosted turns")
    actions.add_parser("resume", help="allow new hosted turns within limits")
    actions.add_parser("status", help="show current limits and UTC day usage")
    report = actions.add_parser("report", help="group usage by sponsor, project and model")
    report.add_argument(
        "--knowledge",
        action="store_true",
        help="knowledge turns only, also grouped by funding and purpose",
    )
    report.add_argument(
        "--from", dest="start", metavar="YYYY-MM-DD", type=date.fromisoformat, required=True
    )
    report.add_argument("--through", metavar="YYYY-MM-DD", type=date.fromisoformat, required=True)


def _change(s: Station, args: argparse.Namespace) -> None:
    if args.action in ("pause", "resume"):
        s.db.execute("UPDATE dispatch_state SET paused=? WHERE id=1", (args.action == "pause",))
        s.record("budget_" + args.action)
        return

    scope, name = ("person", args.person) if args.person is not None else ("project", args.project)
    details = {"scope": scope, "name": name}
    if args.action == "set":
        if args.turns is None and args.tokens is None:
            raise ValueError("Supply --turns or --tokens")
        if any(n is not None and not 0 <= n < 2**63 for n in (args.turns, args.tokens)):
            raise ValueError("Limits must be nonnegative 64-bit signed integers")
        query = (
            "SELECT 1 FROM people WHERE handle=? AND disabled=0"
            if scope == "person"
            else "SELECT 1 FROM agents WHERE project=?"
        )
        if not s.db.execute(query, (name,)).fetchone():
            raise ValueError(f"Unknown or inactive {scope}")
        details.update(turns=args.turns, tokens=args.tokens)
        s.db.execute(
            """INSERT INTO dispatch_limits VALUES(?,?,?,?) ON CONFLICT(scope,name)
               DO UPDATE SET turns=excluded.turns,tokens=excluded.tokens""",
            (scope, name, args.turns, args.tokens),
        )
    elif not s.db.execute(
        "DELETE FROM dispatch_limits WHERE scope=? AND name=?", (scope, name)
    ).rowcount:
        raise ValueError("No such limit")
    s.record("budget_" + args.action, subject=json.dumps(details, sort_keys=True))


def run_command(s: Station, args: argparse.Namespace) -> None:
    if args.action == "report":
        report = knowledge_usage if args.knowledge else project_usage
        for row in report(s, args.start, args.through):
            print(json.dumps(row))
        return
    with s.transaction():
        if args.action != "status":
            _change(s, args)
        day = s.db.execute("SELECT date('now')").fetchone()[0]
        limits = s.db.execute("SELECT * FROM dispatch_limits ORDER BY scope,name")
        status = {
            "day": day,
            "paused": _paused(s),
            "limits": [_status(s, limit, day) for limit in limits],
        }
    print(json.dumps(status))
