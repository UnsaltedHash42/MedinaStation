import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from station import Station
from usage import shared_usage


class SharedUsageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.station = Station(Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(self.station.db.close)
        writer = self.station.register("docs/alex/writer", "Writer")
        self.station.db.execute("INSERT INTO people(handle) VALUES ('alex'),('sam')")
        for sid in ("one", "two"):
            self.station.db.execute(
                "INSERT INTO shared_sessions(id,agent,title,profile) VALUES(?,?,?,?)",
                (sid, writer["id"], "Private title", "private-profile"),
            )

    def turn(
        self,
        sponsor: str,
        usage: dict | None,
        *,
        model: str | None = "fixture/model",
        status: str = "complete",
        sid: str = "one",
    ) -> None:
        self.station.db.execute(
            """INSERT INTO shared_turns(id,session_id,request_key,sponsor,prompt,model,status,usage)
               VALUES(?,?,?,?,?,?,?,?)""",
            (
                uuid4().hex,
                sid,
                uuid4().hex,
                sponsor,
                "Private prompt",
                model,
                status,
                json.dumps(usage) if usage is not None else None,
            ),
        )

    def test_handoff_across_sessions_and_models_preserves_sponsor_after_offboarding(self):
        self.assertEqual(shared_usage(self.station), [])
        usage = {"input": 12, "output": 3, "cacheRead": 0, "cacheWrite": 2, "extra": "private"}
        self.turn("alex", usage)
        self.turn("sam", usage)
        self.turn("alex", usage, sid="two")
        self.turn("sam", usage, model="other/model", sid="two")
        self.station.db.execute("UPDATE people SET disabled=1 WHERE handle='sam'")
        rows = shared_usage(self.station)
        self.assertEqual(
            [(row["sponsor"], row["model"], row["complete"]) for row in rows],
            [("alex", "fixture/model", 2), ("sam", "fixture/model", 1), ("sam", "other/model", 1)],
        )
        self.assertEqual(
            rows[0],
            {
                "sponsor": "alex",
                "model": "fixture/model",
                "complete": 2,
                "running": 0,
                "uncertain": 0,
                "missing_usage": 0,
                "usage": {"input": 24, "output": 6, "cacheRead": 0, "cacheWrite": 4},
                "reported": {"input": 2, "output": 2, "cacheRead": 2, "cacheWrite": 2},
            },
        )

    def test_partial_reports_and_unreported_counters_stay_distinct_from_zero(self):
        self.turn("alex", {"input": 7, "output": 0})
        self.turn("alex", {"input": 11, "cacheRead": 0})
        self.turn("alex", None)
        self.turn("alex", {"input": False, "output": -1, "cacheRead": "5", "cacheWrite": 1.5})
        self.turn("alex", {"input": 99}, status="uncertain")
        self.turn("alex", None, status="running", sid="two")
        (row,) = shared_usage(self.station)
        self.assertEqual((row["complete"], row["running"], row["uncertain"]), (4, 1, 1))
        self.assertEqual(row["missing_usage"], 4)
        self.assertEqual(
            row["usage"], {"input": 18, "output": 0, "cacheRead": 0, "cacheWrite": None}
        )
        self.assertEqual(
            row["reported"], {"input": 2, "output": 1, "cacheRead": 1, "cacheWrite": 0}
        )

    def test_unknown_model_and_unreadable_usage(self):
        self.turn("sam", None, model=None)
        self.station.db.execute("UPDATE shared_turns SET usage='invalid JSON'")
        self.turn("sam", None, model=None, status="uncertain")
        (row,) = shared_usage(self.station)
        self.assertIsNone(row["model"])
        self.assertEqual((row["complete"], row["uncertain"], row["missing_usage"]), (1, 1, 1))
        self.assertEqual(set(row["usage"].values()), {None})
        self.assertEqual(set(row["reported"].values()), {0})
