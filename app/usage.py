"""Host-local usage of shared OMP conversations."""

import json
import sqlite3
from datetime import date
from itertools import groupby
from operator import itemgetter

from station import Station

COUNTERS = ("input", "output", "cacheRead", "cacheWrite")

# Admission and reporting must count the same set of turns, including uncertain runs.
HOSTED_TURNS = """(
    SELECT t.sponsor,a.project,t.model,t.status,t.usage,t.created_at
    FROM shared_turns t JOIN shared_sessions c ON c.id=t.session_id
    JOIN agents a ON a.id=c.agent
    UNION ALL
    SELECT sponsor,project,model,status,usage,created_at FROM knowledge_turns
)"""


def measured_counts(raw: str | None) -> dict[str, int]:
    try:
        data = json.loads(raw or "null")
    except (ValueError, TypeError, RecursionError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: data[key] for key in COUNTERS if type(data.get(key)) is int and data[key] >= 0}


def shared_usage(s: Station) -> list[dict]:
    """Group by the sponsor at dispatch and model."""
    rows = s.db.execute(
        f"SELECT sponsor,model,status,usage FROM {HOSTED_TURNS} ORDER BY sponsor,model"
    )
    return _summarize(rows, ("sponsor", "model"))


def project_usage(s: Station, start: date, through: date) -> list[dict]:
    """Report hosted turns by sponsor, session project and model over inclusive UTC dates."""
    if start > through:
        raise ValueError("The start date must be on or before the end date")
    rows = s.db.execute(
        f"""SELECT sponsor,project,model,status,usage FROM {HOSTED_TURNS}
           WHERE created_at BETWEEN ? AND ? ORDER BY sponsor,project,model""",
        (start.isoformat(), through.isoformat() + " 23:59:59"),
    )
    return _summarize(rows, ("sponsor", "project", "model"))


def knowledge_usage(s: Station, start: date, through: date) -> list[dict]:
    if start > through:
        raise ValueError("The start date must be on or before the end date")
    rows = s.db.execute(
        """SELECT sponsor,project,model,funding,kind,status,usage FROM knowledge_turns
           WHERE created_at BETWEEN ? AND ? ORDER BY sponsor,project,model,funding,kind""",
        (start.isoformat(), through.isoformat() + " 23:59:59"),
    )
    return _summarize(rows, ("sponsor", "project", "model", "funding", "kind"))


def _summarize(rows: sqlite3.Cursor, fields: tuple[str, ...]) -> list[dict]:
    """Only completed turns contribute usage. Null counters mean no measurement."""
    report = []
    for values, turns in groupby(rows, itemgetter(*fields)):
        totals = dict.fromkeys(COUNTERS)
        reported = dict.fromkeys(COUNTERS, 0)
        group = {
            **dict(zip(fields, values, strict=True)),
            "complete": 0,
            "running": 0,
            "uncertain": 0,
            "missing_usage": 0,
            "usage": totals,
            "reported": reported,
        }
        for turn in turns:
            group[turn["status"]] += 1
            if turn["status"] != "complete":
                continue
            counts = measured_counts(turn["usage"])
            for key, value in counts.items():
                totals[key] = (totals[key] or 0) + value
                reported[key] += 1
            if len(counts) != len(COUNTERS):
                group["missing_usage"] += 1
        report.append(group)
    return report
