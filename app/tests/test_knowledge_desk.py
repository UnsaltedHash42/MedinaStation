"""Personal Desk metadata across workspaces and private knowledge requests."""

import json
import sqlite3

from test_accounts import NamedProfiles

import remote
from access import disable
from desk import overview


class KnowledgeDeskTests(NamedProfiles):
    def items(self, who, **filters):
        return self.call(who, "desk", **filters)["items"]

    def draft(self, who="sam", **args):
        return self.call(
            who,
            "kb_propose",
            title="Private title",
            source="Private source",
            body="Private body",
            **({"base": "0"} | args),
        )

    def publication(self):
        package = self.draft()
        ref = {"id": package["id"], "revision": "1"}
        self.call("sam", "kb_publish", **ref)
        return ref

    def ask(self, ref, *, key="Private retry", who="alex", send=True):
        proposal = self.call(
            who, "qa_propose", **ref, question="Private question", request_key=key
        )
        if send:
            self.call(who, "qa_send", id=proposal["id"])
        return proposal["id"]

    def test_owners_only_and_proposal_is_hidden_until_sent(self):
        ref = self.publication()
        self.call("sam", "delegate", person="lee")
        self.call("alex", "delegate", person="lee")
        self.call("sam", "delegate", person="alex")
        self.call("alex", "delegate", person="sam")
        receipt = self.ask(ref, send=False)
        self.assertEqual(self.items("sam"), [])
        self.assertEqual(self.items("lee"), [])
        (out,) = self.items("alex", project="docs", actionable="1")
        self.assertEqual((out["kind"], out["action"], out["peer"]), ("qa_out", "send", "sam"))
        self.assertEqual(self.items("alex", project="schema"), [])
        self.call("alex", "qa_send", id=receipt)
        self.assertEqual(self.items("alex", actionable="1"), [])
        self.assertEqual(self.items("sam", project="docs"), [])
        (waiting,) = self.items("alex")
        self.assertEqual((waiting["kind"], waiting["state"]), ("qa_out", "queued"))
        (incoming,) = self.items("sam", actionable="1")
        self.assertEqual(
            (incoming["kind"], incoming["action"], incoming["peer"]), ("qa_in", "reply", "alex")
        )
        self.assertEqual(incoming["address"], self.reviewer)
        self.assertEqual(incoming["expires_at"], waiting["expires_at"])
        self.call("sam", "qa_answer", id=receipt, answer="Private answer")
        self.assertEqual(self.items("lee"), [])
        for user, peer_address in [("sam", self.writer), ("alex", self.reviewer)]:
            self.assertEqual(self.items(user, actionable="1"), [])
            page = self.call(user, "desk")
            (done,) = page["items"]
            self.assertEqual(
                (done["id"], done["revision"], done["state"]), (receipt, 1, "answered")
            )
            self.assertIsNone(done["holder"])
            self.assertIsNone(done["expires_at"])
            for private in ("Private", peer_address, ref["id"]):
                self.assertNotIn(private, json.dumps(page))
            self.assertIn("revision 1", remote.render("desk", page))

    def test_owner_review_mixed_paging_and_stale_edits(self):
        ref = self.publication()
        self.call("sam", "delegate", person="lee")
        self.draft("alex", id=ref["id"], base="1")
        self.draft("alex", id=ref["id"], base="1")
        self.station.db.execute(
            "UPDATE knowledge_revisions SET created_at=CURRENT_TIMESTAMP WHERE state='draft'"
        )
        self.assertEqual(self.items("lee"), [])
        self.assertEqual(self.items("alex"), [])
        self.send()
        self.ask(ref)
        rows = self.items("sam", actionable="1")
        self.assertEqual([r["kind"] for r in rows], ["qa_in", "inbox", "kb", "kb"])
        self.assertNotIn("revision", rows[1])
        self.assertEqual([r["revision"] for r in rows[2:]], [2, 3])
        self.assertEqual((rows[2]["action"], rows[2]["peer"]), ("review", "alex"))
        self.assertNotIn("Private", json.dumps(rows))
        page = self.call("sam", "desk", actionable="1", limit="3")
        self.assertEqual(page["next_offset"], 3)
        self.assertEqual(page["items"] + self.items("sam", actionable="1", offset="3"), rows)
        self.call("sam", "kb_publish", id=ref["id"], revision="3")
        self.assertEqual([r["kind"] for r in self.items("sam")], ["inbox"])

    def test_expiry_and_retention_without_a_sweep(self):
        ref = self.publication()
        first = self.ask(ref)
        self.call("sam", "qa_answer", id=first, answer="Private answer")
        pending = self.ask(ref, key="second")
        db = self.station.db
        db.execute("UPDATE consultations SET expires_at=CURRENT_TIMESTAMP")
        for user in ("alex", "sam"):
            self.assertEqual([row["id"] for row in self.items(user)], [first])
        db.execute(
            "UPDATE consultations SET closed_at=datetime('now','-7 days') WHERE id=?", (first,)
        )
        self.assertEqual(self.items("sam"), [])
        self.assertEqual(
            db.execute("SELECT state FROM consultations WHERE id=?", (pending,)).fetchone()[0],
            "queued",
        )
        db.execute("UPDATE consultations SET expires_at=datetime('now','+1 hour')")
        self.draft("lee", id=ref["id"], base="1")
        self.assertEqual(len(self.items("sam")), 2)
        db.execute(
            "UPDATE knowledge_revisions SET expires_at=CURRENT_TIMESTAMP WHERE state='published'"
        )
        self.assertEqual(self.items("sam"), [])
        self.assertEqual(self.items("alex"), [])

    def test_personal_request_stays_with_requester_while_copy_active(self):
        ref = self.publication()
        self.call("sam", "copy_enable", **ref)
        receipt = self.ask(ref, send=False)
        self.station.db.execute(
            """UPDATE consultations SET state='personal', answer='Private synthesis',
               closed_at=CURRENT_TIMESTAMP WHERE id=?""",
            (receipt,),
        )
        (row,) = self.items("alex")
        self.assertEqual((row["kind"], row["state"], row["action"]), ("qa_out", "personal", None))
        self.assertNotIn("Private", json.dumps(row))
        self.assertEqual(self.items("sam"), [])
        self.call("sam", "copy_disable", **ref)
        self.assertEqual(self.items("alex"), [])

    def test_inactive_people_cannot_leave_visible_work(self):
        ref = self.publication()
        self.ask(ref)
        self.draft("lee", id=ref["id"], base="1")
        db = self.station.db
        db.execute("INSERT INTO identity_links VALUES('lee','local','l',1)")
        self.assertEqual([r["kind"] for r in self.items("sam")], ["qa_in"])
        db.execute("INSERT INTO identity_links VALUES('alex','local','a',1)")
        self.assertEqual(self.items("sam"), [])
        db.execute("UPDATE identity_links SET suspended=0")
        self.assertEqual(len(self.items("sam")), 2)
        disable(self.station, "sam")
        self.assertEqual(self.items("alex"), [])

    def test_registry_query_never_reads_content_or_model_usage(self):
        ref = self.publication()
        self.ask(ref)
        self.draft()
        db = self.station.db
        device = db.execute("SELECT device FROM person_keys WHERE person='sam'").fetchone()[0]
        private = {"title", "source", "source_hash", "body", "question", "answer", "retry_key"}

        def authorize(op, table, column, *_):
            if op == sqlite3.SQLITE_READ and (table == "knowledge_turns" or column in private):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        db.set_authorizer(authorize)
        try:
            items = overview(self.station, "sam", device, {})["items"]
        finally:
            db.set_authorizer(None)
        self.assertEqual([row["kind"] for row in items], ["qa_in", "kb"])
