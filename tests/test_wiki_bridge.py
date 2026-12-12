import argparse
import hashlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import uuid4

from test_accounts import NamedProfiles

import remote
import wiki_bridge

AGENT = "docs/alex/writer"
PAGE = "pages/tools/release.md"
HEADING = "Review"
EXCERPT = "Check the date.\n\n~~~text\n## Example\n~~~"
MARKDOWN = f"""---
summary: private-summary
---
# Instructions
private-introduction
## Review
{EXCERPT}
### Restricted
private-rest
"""


class WikiTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.staging = Path(temp.name).resolve()
        self.wiki = self.staging / "wiki"
        self.page = self.wiki / PAGE
        self.page.parent.mkdir(parents=True)
        self.page.write_text(MARKDOWN, encoding="utf-8")
        self.enterContext(patch.dict(os.environ, MEDINA_WIKI=str(self.wiki)))
        self.parser = argparse.ArgumentParser()
        self.parser.add_argument("--as", dest="address")
        wiki_bridge.add_client(self.parser.add_subparsers(dest="cmd"))
        self.call = Mock()
        self.id = str(uuid4())

    def client(self, action, *args, agent=AGENT, stdin=""):
        selection = [PAGE, "--section", HEADING] if action in ("preview", "propose") else [self.id]
        command = self.parser.parse_args(["--as", agent, "wiki", action, *selection, *args])
        with patch("sys.stdin", io.StringIO(stdin)):
            return wiki_bridge.run_client(command, self.call)

    def package(self):
        payload = self.client("preview")["proposal"]
        package = dict(
            payload, id=self.id, revision=2, state="published", body="Check date and signature."
        )
        package["hash"] = hashlib.sha256(package["body"].encode()).hexdigest()
        self.call.return_value = package
        return package

    def test_explicit_preview_then_send_only_the_selected_section(self):
        preview = self.client("preview")
        self.call.assert_not_called()
        data = preview["proposal"]
        self.assertEqual(data["body"], EXCERPT)
        self.assertEqual(data["source_hash"], hashlib.sha256(EXCERPT.encode()).hexdigest())
        self.assertEqual(data["source"], f"wiki:{PAGE}#{HEADING}")
        self.assertNotIn(str(self.wiki), json.dumps(data))
        self.assertNotIn("private-", json.dumps(data))
        self.client("propose", "--confirm", preview["confirm"])
        self.call.assert_called_once_with("kb_propose", args=data, address=AGENT)

    def test_review_binds_agent_base_replacement_and_original_section(self):
        flags = ["--id", self.id, "--base", "2", "--replacement"]
        preview = self.client("preview", *flags, stdin="Edited")
        self.assertEqual(
            preview["proposal"]["source_hash"], self.client("preview")["proposal"]["source_hash"]
        )
        send = [*flags, "--confirm", preview["confirm"]]
        with self.assertRaises(ValueError):
            self.client("propose", *send, stdin="Edited", agent="docs/sam/scribe")
        with self.assertRaises(ValueError):
            self.client("propose", *send, "--base", "3", stdin="Edited")
        with self.assertRaises(ValueError):
            self.client("propose", *send, stdin="Other")
        self.page.write_text(MARKDOWN.replace(EXCERPT, "Changed"))
        with self.assertRaises(ValueError):
            self.client("propose", *send, stdin="Edited")
        self.call.assert_not_called()

    def test_refuse_unsafe_paths_symlinks_and_non_pages(self):
        for page in (
            "../test.md",
            "pages/../team.md",
            "sources/test.md",
            "/pages/a.md",
            "pages/a.py",
        ):
            with self.subTest(page=page), self.assertRaises(ValueError):
                wiki_bridge._read_page(self.wiki, page)
        elsewhere = self.staging / "elsewhere.md"
        self.page.rename(elsewhere)
        self.page.symlink_to(elsewhere)
        with self.assertRaises(OSError):
            self.client("preview")
        (self.wiki / "pages" / "other").symlink_to(self.staging)
        with self.assertRaises(OSError):
            wiki_bridge._read_page(self.wiki, "pages/other/elsewhere.md")
        self.call.assert_not_called()

    def test_refuse_ambiguous_oversized_and_empty_sections(self):
        for text in (
            MARKDOWN + "## Review\nDuplicate",
            "## Review\n~~~\n",
            "## Review\n## Skip\nSecret",
            "## Review\nPublic\n\nPrivate\n=======\nSensitive",
            "## Review\nPublic\n\nPrivate\n---\nSensitive",
            "<!--\n## Review\nSensitive\n-->\n## Next",
            "## Review\nPublic\n<!--\n## Scratch\nPrivate\n-->",
            "## Review\nPublic <!-- private editor note -->",
            "## Review\nSome text\x1cnext line",
            "## Review\n" + "A" * 6001,
            "## Review\n" + "試" * 4100,
            "## Review\ntext\x1b[2J",
        ):
            self.page.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                self.client("preview")
        self.call.assert_not_called()

    def test_boundaries_ignore_comments_and_code_and_preserve_line_breaks(self):
        markdown = (
            "<!--\n## Review\nPrivate\n-->\n## Review\nPublic\n\n---\n"
            "~~~\n<!--\nTitle\n===\n## Example\n~~~\n## Next\nPrivate"
        )
        self.page.write_bytes(markdown.replace("\n", "\r\n").encode())
        self.assertEqual(
            self.client("preview")["proposal"]["body"],
            "Public\n\n---\n~~~\n<!--\nTitle\n===\n## Example\n~~~",
        )

    def test_pin_reviewed_revision_before_export(self):
        self.package()
        with self.assertRaisesRegex(ValueError, "revision"):
            self.client("export", "--revision", "0", "--out", str(self.staging))
        self.call.assert_not_called()
        self.assertEqual(self.client("status", "--revision", "2")["revision"], 2)
        self.call.assert_called_once_with(
            "kb_read", args={"id": self.id, "revision": "2"}, address=AGENT
        )
        with self.assertRaisesRegex(ValueError, "revision"):
            self.client("export", "--revision", "1", "--out", str(self.staging))
        self.assertFalse(list(self.staging.glob("medina-*.md")))

    def test_interrupted_export_never_leaves_a_partial_proposal(self):
        self.package()
        before = set(self.staging.iterdir())
        fdopen = os.fdopen

        def fail_write(fd, mode, **kwargs):
            if mode == "w":
                os.close(fd)
                raise OSError("Write unavailable")
            return fdopen(fd, mode, **kwargs)

        with (
            patch("wiki_bridge.os.fdopen", side_effect=fail_write),
            self.assertRaisesRegex(OSError, "Write unavailable"),
        ):
            self.client("export", "--out", str(self.staging))
        self.assertEqual(set(self.staging.iterdir()), before)
        result = self.client("export", "--out", str(self.staging))
        self.assertEqual(set(self.staging.iterdir()) - before, {Path(result["path"])})

    def test_check_drift_and_block_stale_exports(self):
        package = self.package()
        self.page.write_text(MARKDOWN.replace("private-rest", "Other edit"))
        self.assertEqual(self.client("status")["status"], "current")
        for changed, state in (
            ("## Review\nChanged", "changed"),
            ("## Review\n" + package["body"], "matches_package"),
            ("## Moved\nChanged", "missing"),
        ):
            self.page.write_text(changed)
            self.assertEqual(self.client("status")["status"], state)
            with self.assertRaises(ValueError):
                self.client("export", "--out", str(self.staging))
        self.page.unlink()
        self.assertEqual(self.client("status")["status"], "missing")

    def test_export_only_published_text_to_a_new_private_staging_file(self):
        package = self.package()
        package["state"] = "draft"
        with self.assertRaises(ValueError):
            self.client("export", "--out", str(self.staging))
        package["state"] = "published"
        shortcut = self.staging / "shortcut"
        shortcut.symlink_to(self.wiki)
        targets = [self.wiki, self.page.parent, shortcut]
        other_spelling = self.staging / "WIKI" / "pages"
        if other_spelling.exists() and other_spelling.samefile(self.wiki / "pages"):
            targets.append(other_spelling)
        for path in targets:
            with self.assertRaises(ValueError):
                self.client("export", "--out", str(path))
        result = self.client("export", "--out", str(self.staging))
        self.call.assert_called_with("kb_read", args={"id": self.id}, address=AGENT)
        path = Path(result["path"])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        proposal = path.read_text()
        self.assertIn(package["body"], proposal)
        self.assertIn(package["source_hash"], proposal)
        self.assertNotIn(EXCERPT, proposal)
        self.assertNotIn("private-", proposal)
        self.assertEqual(self.page.read_text(), MARKDOWN)
        with self.assertRaises(FileExistsError):
            self.client("export", "--out", str(self.staging))
        self.assertEqual(path.read_text(), proposal)

    def test_server_metadata_cannot_escape_local_wiki_or_change_approved_text(self):
        package = self.package()
        for invalid in (None, [], dict(package, source_hash={"invalid": 1})):
            self.call.return_value = invalid
            with self.assertRaises(ValueError):
                self.client("status")
        self.call.return_value = package
        package["source"] = "wiki:pages/../file.md#Review"
        with self.assertRaises(ValueError):
            self.client("status")
        package["source"] = "Team handbook"
        self.assertEqual(self.client("status")["status"], "unlinked")
        package["body"] = "Changed"
        with self.assertRaises(ValueError):
            self.client("export", "--out", str(self.staging))


class WikiExchange(NamedProfiles):
    def wiki(self, who, *flags, stdin=""):
        args = ["remote.py", "wiki", *flags, "--root", str(self.root / "wiki")]
        with patch.object(sys, "argv", args), patch("sys.stdin", io.StringIO(stdin)):
            return wiki_bridge.run_client(
                remote.parse_args(),
                lambda op, args, address: self.call(who, op, address=address, **args),
            )

    def propose(self, who, *options, stdin=""):
        page = [PAGE, "--section", HEADING, *options]
        digest = self.wiki(who, "preview", *page, stdin=stdin)["confirm"]
        return self.wiki(who, "propose", *page, "--confirm", digest, stdin=stdin)

    def test_team_edits_need_owner_approval_before_external_staging(self):
        page = self.root / "wiki" / PAGE
        page.parent.mkdir(parents=True)
        page.write_text(MARKDOWN)
        package_id = self.propose("alex")["id"]
        self.call("sam", "kb_read", id=package_id, expected=403)
        self.call("alex", "kb_publish", id=package_id, revision="1")
        self.assertEqual(self.wiki("sam", "status", package_id)["status"], "current")
        draft = self.propose(
            "sam", "--id", package_id, "--base", "1", "--replacement", stdin="Add a date."
        )
        self.assertEqual((draft["author"], draft["owner"]), ("sam", "alex"))
        self.call("sam", "kb_publish", id=package_id, revision="2", expected=403)
        self.assertEqual(self.wiki("sam", "status", package_id)["revision"], 1)
        self.call("alex", "kb_publish", id=package_id, revision="2")
        result = self.wiki("sam", "export", package_id, "--revision", "2", "--out", str(self.root))
        self.assertEqual(result["revision"], 2)
        self.assertIn("Add a date.", Path(result["path"]).read_text())
        self.assertEqual(page.read_text(), MARKDOWN)
        self.call("alex", "kb_withdraw", id=package_id, revision="2")
        self.call("sam", "kb_read", id=package_id, expected=403)
