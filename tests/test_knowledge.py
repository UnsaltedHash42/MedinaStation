"""Knowledge release, joint editing, withdrawal and disclosure boundaries."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from test_accounts import NamedProfiles

import knowledge
import ledger
from access import disable
from hosted import dispatch


class KnowledgeTests(NamedProfiles):
    def propose(self, who="sam", **changes):
        args = {
            "title": "Retest notes",
            "source": "wiki:pages/process/reviews.md#Retest notes",
            "source_hash": "a" * 64,
            "body": "  Include the revision.\n\tRecord the date.  ",
            "base": "0",
        }
        return self.call(who, "kb_propose", **(args | changes))

    @staticmethod
    def ref(draft):
        return {"id": draft["id"], "revision": str(draft["revision"])}

    def publish(self, draft, **options):
        return self.call("sam", "kb_publish", **self.ref(draft), **options)

    def test_review_then_publish_across_projects_without_private_fields(self):
        draft = self.propose()
        ref = self.ref(draft)
        self.assertEqual(self.call("alex", "kb_find"), [])
        self.call("alex", "kb_read", id=draft["id"], expected=403)
        self.call("alex", "kb_draft", **ref, expected=403)
        self.call("alex", "kb_publish", **ref, expected=403)
        self.propose("alex", id=draft["id"], base="1", expected=403)
        (review,) = self.call("sam", "kb_review")
        self.assertEqual(review["state"], "draft")
        self.assertNotIn("body", review)
        inspected = self.call("sam", "kb_draft", **ref)
        self.assertEqual(inspected["body"], draft["body"])
        approved = self.publish(draft)
        self.assertEqual(approved["owner"], "sam")
        self.assertEqual(approved["state"], "published")
        self.assertEqual(
            datetime.fromisoformat(approved["expires_at"])
            - datetime.fromisoformat(approved["published_at"]),
            timedelta(days=7),
        )
        result = self.call("alex", "kb_read", **ref)
        self.assertEqual(result["body"], draft["body"])
        self.assertEqual(result["hash"], hashlib.sha256(draft["body"].encode()).hexdigest())
        self.assertEqual(result["source_hash"], "a" * 64)
        self.assertEqual(result["agent"], self.station.agent(self.reviewer)["id"])
        self.assertTrue(
            set(result).isdisjoint({"address", "project", "session", "device", "head", "base"})
        )
        (card,) = self.call("alex", "kb_find", q="RETEST")
        self.assertEqual(card, {k: v for k, v in result.items() if k != "body"})
        self.assertEqual(self.call("sam", "kb_review"), [])
        self.call("sam", "kb_publish", **ref, expected=400)
        self.assertEqual(self.call("alex", "kb_history", id=draft["id"]), [])
        events = list(
            map(
                tuple,
                self.station.db.execute(
                    "SELECT * FROM events WHERE request_id=? ORDER BY seq", (draft["id"],)
                ),
            )
        )
        self.assertEqual([r[3] for r in events], ["kb_propose", "kb_publish"])
        for key in ("title", "body", "source", "source_hash"):
            self.assertNotIn(draft[key], str(events))
        ledger.verify(self.station.db)

    def test_teammates_propose_owner_decides_and_stale_edits_fail(self):
        original = self.publish(self.propose())
        id = original["id"]
        first = self.propose("alex", id=id, base="1", body="Use date and reviewer")
        second = self.propose("lee", id=id, base="1", body="Only date")
        self.assertEqual([first["revision"], second["revision"]], [2, 3])
        self.call("alex", "kb_draft", **self.ref(second), expected=403)
        self.call("alex", "kb_publish", **self.ref(first), expected=403)
        self.assertEqual(self.call("sam", "kb_read", id=id)["body"], original["body"])
        self.assertEqual(self.call("lee", "kb_find", q="Only date"), [])
        self.assertEqual(self.call("sam", "kb_draft", **self.ref(first))["author"], "alex")
        self.publish(first, ttl_days="1")
        self.assertEqual(self.call("lee", "kb_read", **self.ref(first))["owner"], "sam")
        self.publish(second, expected=400)
        self.call("alex", "kb_read", **self.ref(original), expected=400)
        self.propose("alex", id=id, base="1", expected=400)
        history = self.call("sam", "kb_history", id=id)
        self.assertEqual([r["state"] for r in history], ["stale", "published", "superseded"])
        self.assertEqual(self.call("sam", "kb_history", id=id, limit="1", offset="1"), history[1:2])
        self.call("sam", "kb_history", id=id, limit="101", expected=400)

    def test_restore_always_requires_a_fresh_publication(self):
        original = self.publish(self.propose())
        id = original["id"]
        rejected = self.propose("lee", id=id, base="1", body="Old advice")
        self.call("sam", "kb_reject", **self.ref(rejected))
        self.call("sam", "kb_restore", **self.ref(rejected), base="1", expected=400)
        self.call("sam", "kb_version", **self.ref(rejected), expected=400)
        latest = self.publish(self.propose(id=id, base="1", body="New advice"))
        self.call("sam", "kb_withdraw", **self.ref(original), expected=400)
        self.call("lee", "kb_withdraw", **self.ref(latest), expected=403)
        self.call("sam", "kb_withdraw", **self.ref(latest))
        self.call("lee", "kb_version", **self.ref(original), expected=403)
        self.assertEqual(self.call("sam", "kb_version", **self.ref(latest))["state"], "withdrawn")
        self.assertEqual(
            self.call("sam", "kb_version", **self.ref(original))["body"], original["body"]
        )
        self.assertEqual(self.call("lee", "kb_find"), [])
        self.propose("lee", id=id, base="3", expected=403)
        self.call("lee", "kb_restore", **self.ref(original), base="3", expected=403)
        self.call("sam", "kb_restore", **self.ref(original), base="1", expected=400)
        restored = self.call("sam", "kb_restore", **self.ref(original), base="3")
        self.assertEqual(restored["revision"], 4)
        self.assertEqual(restored["state"], "draft")
        self.call("alex", "kb_read", id=id, expected=403)
        self.assertEqual(self.publish(restored)["restored_from"], 1)
        current = self.call("alex", "kb_read", id=id)
        self.assertEqual(current["hash"], original["hash"])
        self.assertEqual(current["revision"], 4)

    def test_expired_reference_blocks_read_and_late_contributor_publish(self):
        id = self.publish(self.propose())["id"]
        edit = self.propose("alex", id=id, base="1")
        self.station.db.execute(
            "UPDATE knowledge_revisions SET expires_at=CURRENT_TIMESTAMP WHERE id=? AND revision=1",
            (id,),
        )
        self.assertEqual(self.call("sam", "kb_history", id=id)[1]["state"], "expired")
        self.call("lee", "kb_read", id=id, expected=403)
        self.assertEqual(self.call("lee", "kb_find"), [])
        self.publish(edit, expected=403)
        with self.assertRaises(PermissionError):
            knowledge.current(self.station, id)

    def test_restore_keeps_original_author_and_rechecks_at_release(self):
        id = self.publish(self.propose())["id"]
        contribution = self.publish(self.propose("lee", id=id, base="1", body="Keep this note"))
        self.call("sam", "kb_withdraw", **self.ref(contribution))
        restore = self.call("sam", "kb_restore", **self.ref(contribution), base="2")
        self.assertEqual(restore["author"], "lee")
        self.station.db.execute("INSERT INTO identity_links VALUES('lee','local','person-l',1)")
        self.publish(restore, expected=403)
        self.station.db.execute("UPDATE identity_links SET suspended=0")
        self.publish(restore)
        self.assertEqual(self.call("alex", "kb_read", id=id)["author"], "lee")

    def test_no_authority_from_mail_or_other_owned_agents(self):
        draft = self.propose()
        self.call("sam", "delegate", person="lee")
        self.call("lee", "kb_draft", address=self.reviewer, **self.ref(draft), expected=403)
        self.station.register("schema/sam/other", "Second")
        self.call("sam", "kb_publish", address="schema/sam/other", **self.ref(draft), expected=403)
        self.client_keys["mail"] = self.call("sam", "open_omp", address=self.reviewer)["token"]
        self.call("mail", "kb_review", expected=403)
        self.client_keys["workload"] = self.call("sam", "open_knowledge", address=self.reviewer)[
            "token"
        ]
        self.call("workload", "kb_publish", **self.ref(draft), expected=403)
        self.call("workload", "kb_draft", **self.ref(draft), expected=403)

    def test_agent_can_only_prepare_own_drafts_and_read_published_text(self):
        package = self.publish(self.propose())
        self.client_keys["quill"] = self.call("alex", "open_knowledge")["token"]
        (result,) = self.call("quill", "kb_find")
        self.assertNotIn("body", result)
        content = self.call("quill", "kb_read", **self.ref(package))
        self.assertEqual(content["body"], package["body"])
        self.assertTrue(set(content).isdisjoint({"source_hash", "author", "address", "project"}))
        self.propose("quill", id=package["id"], base="1", expected=403)
        self.assertEqual(self.call("sam", "kb_review"), [])
        draft = self.propose("quill")
        self.assertEqual(set(draft), {"id", "revision", "state"})
        self.assertEqual(self.call("alex", "kb_draft", **self.ref(draft))["owner"], "alex")
        self.call("quill", "kb_publish", **self.ref(draft), expected=403)
        self.call("sam", "kb_read", **self.ref(draft), expected=403)

    def test_disabled_or_suspended_author_or_owner_fails_closed(self):
        id = self.publish(self.propose())["id"]
        edit = self.propose("alex", id=id, base="1")
        self.station.db.execute("INSERT INTO identity_links VALUES('alex','local','person-a',1)")
        self.publish(edit, expected=403)
        self.station.db.execute("UPDATE identity_links SET suspended=0")
        self.publish(edit)
        self.station.db.execute("UPDATE identity_links SET suspended=1")
        self.call("lee", "kb_read", id=id, expected=403)
        self.assertEqual(self.call("lee", "kb_find"), [])
        self.station.db.execute("UPDATE identity_links SET suspended=0")
        self.call("lee", "kb_read", id=id)
        disable(self.station, "sam")
        self.call("lee", "kb_read", id=id, expected=403)
        self.assertEqual(self.call("lee", "kb_find"), [])

    def test_oidc_policy_requires_current_issuer(self):
        db = self.station.db
        self.assertTrue(knowledge.active(self.station, "alex"))
        db.execute("UPDATE identity_provider SET config=?", (json.dumps({"issuer": "test"}),))
        self.assertFalse(knowledge.active(self.station, "alex"))
        db.execute("INSERT INTO identity_links VALUES('alex','wrong','person-a',0)")
        self.assertFalse(knowledge.active(self.station, "alex"))
        db.execute("UPDATE identity_links SET issuer='test'")
        self.assertTrue(knowledge.active(self.station, "alex"))
        self.assertFalse(knowledge.active(self.station, "not-enrolled"))

    def test_validation_preserves_unicode_and_rejects_control_text(self):
        for bad in [
            {"base": "1"},
            {"base": "-1"},
            {"title": "multiple\nlines"},
            {"title": "x" * 141},
            {"body": "\x1b[31m"},
            {"body": "\t  \n"},
            {"body": "x" * 6001},
            {"body": "火" * 4001},
            {"source": "path\u202eevil"},
            {"source": "x" * 251},
            {"source_hash": "not-a-hash"},
        ]:
            with self.subTest(bad=list(bad)):
                self.propose(expected=400, **bad)
        self.assertEqual(self.call("sam", "kb_review"), [])
        valid = self.propose(body="\tFirst\nHello, 世界!\n")
        for invalid in ("+1", "0", "91", "1.0", "1e2", "1 month"):
            self.publish(valid, ttl_days=invalid, expected=400)
        self.assertEqual(self.publish(valid, ttl_days="90")["body"], valid["body"])

    def test_two_devices_publish_only_one_competing_draft(self):
        id = self.publish(self.propose())["id"]
        self.enroll("tablet", "sam")
        drafts = [self.propose(who, id=id, base="1", body=who) for who in ("alex", "lee")]

        def publish_from(device, draft):
            try:
                code, _ = dispatch(
                    self.root,
                    self.client_keys[device],
                    {"op": "kb_publish", "args": self.ref(draft)},
                )
            except ValueError:
                return False
            return code == 200

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(publish_from, ("sam", "tablet"), drafts)), 1)
        self.assertEqual(len(self.call("sam", "kb_find")), 1)
        self.assertEqual(self.call("sam", "kb_review"), [])
        ledger.verify(self.station.db)
