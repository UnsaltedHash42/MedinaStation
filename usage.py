"""Host-local usage of shared OMP conversations."""

import json
from itertools import groupby
from operator import itemgetter

from station import Station

COUNTERS = ("input", "output", "cacheRead", "cacheWrite")


def shared_usage(s: Station) -> list[dict]:
    """Group by the sponsor at dispatch and model.

    Only completed turns contribute to usage. Each subtotal is null until a
    turn reports that counter. Reported counts show the coverage of each
    subtotal. Missing usage counts completed turns missing at least one counter.
    """
    rows = s.db.execute(
        "SELECT sponsor,model,status,usage FROM shared_turns ORDER BY sponsor,model"
    )
    report = []
    for (sponsor, model), turns in groupby(rows, itemgetter("sponsor", "model")):
        totals = dict.fromkeys(COUNTERS)
        reported = dict.fromkeys(COUNTERS, 0)
        group = {
            "sponsor": sponsor,
            "model": model,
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
            try:
                data = json.loads(turn["usage"] or "null")
            except (ValueError, TypeError, RecursionError):
                data = None
            missing = False
            for key in COUNTERS:
                value = data.get(key) if isinstance(data, dict) else None
                if type(value) is not int or value < 0:
                    missing = True
                    continue
                totals[key] = (totals[key] or 0) + value
                reported[key] += 1
            if missing:
                group["missing_usage"] += 1
        report.append(group)
    return report
