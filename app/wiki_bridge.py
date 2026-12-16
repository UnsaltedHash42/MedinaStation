"""Review a local Markdown section and exchange proposals with MedinaStation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path
from uuid import UUID, uuid4

MAX_PAGE_BYTES = 1024 * 1024
PAGE = re.compile(r"pages/(?:[\w-]+/)*[\w-][\w. -]*\.md")
HEADING = re.compile(r" {0,3}#{1,6}(?:[ \t]+(.*)|$)")
SETEXT = re.compile(r" {0,3}(?:=+|-+)[ \t]*")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")


class MissingHeading(ValueError):
    pass


def add_client(sub: argparse._SubParsersAction) -> None:
    wiki = sub.add_parser("wiki", help="exchange reviewed sections with a local Markdown wiki")
    actions = wiki.add_subparsers(dest="wiki_cmd", required=True)
    for name, description in (
        ("preview", "show exactly what would be proposed, without sending"),
        ("propose", "send the reviewed section for package owner approval"),
        ("status", "compare an approved revision with the local wiki"),
        ("export", "stage an approved revision for wiki review"),
    ):
        action = actions.add_parser(name, help=description)
        action.add_argument(
            "--root",
            type=Path,
            default=os.getenv("MEDINA_WIKI"),
            help="wiki checkout root (or MEDINA_WIKI)",
        )
        if name in ("preview", "propose"):
            action.add_argument("page", help="relative path under pages/")
            action.add_argument("--section", required=True, help="unique Markdown heading text")
            action.add_argument("--id", type=UUID, help="update this package")
            action.add_argument("--base", type=int, default=0, help="approved revision to update")
            action.add_argument(
                "--replacement",
                action="store_true",
                help="read proposed replacement text from stdin",
            )
            if name == "propose":
                action.add_argument("--confirm", required=True, help="digest from wiki preview")
        else:
            action.add_argument("id", type=UUID)
            action.add_argument("--revision", type=int, help="require this published revision")
            if name == "export":
                action.add_argument(
                    "--out",
                    required=True,
                    type=Path,
                    help="existing staging directory outside the wiki",
                )


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_page(root: Path, page: str) -> str:
    if not PAGE.fullmatch(page):
        raise ValueError("Expected a Markdown file under pages/")
    # Open each component relative to the pinned directory. Never follow a wiki symlink.
    flags = os.O_RDONLY | os.O_NOFOLLOW
    directory = os.open(root, flags | os.O_DIRECTORY)
    try:
        *parts, name = page.split("/")
        for part in parts:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        with os.fdopen(os.open(name, flags | os.O_NONBLOCK, dir_fd=directory), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Wiki pages must be regular files without hard links")
            data = stream.read(MAX_PAGE_BYTES + 1)
    finally:
        os.close(directory)
    if len(data) > MAX_PAGE_BYTES or b"\0" in data:
        raise ValueError("Expected a UTF-8 Markdown page up to 1 MiB")
    return data.decode("utf-8-sig")


def _section(markdown: str, title: str) -> str:
    # splitlines also treats control characters as Markdown line boundaries.
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    offset = 0
    if lines and lines[0] == "---":
        try:
            offset = lines.index("---", 1) + 1
        except ValueError:
            raise ValueError("Unclosed wiki front matter") from None
    fence = ""
    in_comment = False
    start = end = None
    for i in range(offset, len(lines)):
        line = lines[i]
        if fence:
            if re.fullmatch(r" {0,3}" + fence + fence[0] + r"*[ \t]*", line):
                fence = ""
            continue
        if in_comment:
            in_comment = "-->" not in line or line.rfind("<!--") > line.rfind("-->")
            continue
        if match := FENCE.match(line):
            fence = match[1]
            continue
        in_comment = line.rfind("<!--") > line.rfind("-->")
        if match := HEADING.fullmatch(line):
            if start is not None and end is None:
                end = i
            label = re.sub(r"[ \t]+#+[ \t]*$", "", match[1] or "").strip()
            if label == title:
                if start is not None:
                    raise ValueError("The section heading must be unique")
                start = i + 1
        if start is not None and end is None:
            if "<!--" in line:
                raise ValueError("Selected section contains an HTML comment outside fenced code")
            if i > start and lines[i - 1].strip() and SETEXT.fullmatch(line):
                raise ValueError(
                    "Ambiguous section boundary. Use # headings or a blank line before a rule"
                )
    if fence:
        raise ValueError("Unclosed wiki code fence")
    if start is None:
        raise MissingHeading("Section missing. Select an exact Markdown heading")
    return _body("\n".join(lines[start:end]).strip("\n"))


def _body(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 6000
        or len(value.encode("utf-8")) > 12000
    ):
        raise ValueError("Section must contain 1–6000 characters and at most 12000 UTF-8 bytes")
    if any(not ch.isprintable() and ch not in "\n\t" for ch in value):
        raise ValueError("Unexpected control character in section")
    return value


def _proposal(args: argparse.Namespace, root: Path) -> dict:
    if (args.id is None and args.base != 0) or (args.id is not None and args.base < 1):
        raise ValueError("Supply both --id and a positive --base to update a package")
    title = args.section.strip()
    source = f"wiki:{args.page}#{title}"
    if not title or len(title) > 140 or len(source) > 250 or not source.isprintable():
        raise ValueError("Use a heading up to 140 characters and a source up to 250 characters")
    section = _section(_read_page(root, args.page), title)
    body = _body(sys.stdin.read(6001)) if args.replacement else section
    payload = {
        "title": title,
        "body": body,
        "source": source,
        "source_hash": _digest(section),
        "base": str(args.base),
    }
    if args.id:
        payload["id"] = str(args.id)
    return payload


def _status(root: Path, package: dict) -> str:
    source = package["source"]
    if not source.startswith("wiki:"):
        return "unlinked"
    page, _, title = source[5:].partition("#")
    if not title or not package.get("source_hash"):
        raise ValueError("Missing wiki section or source digest")
    try:
        section = _section(_read_page(root, page), title)
    except (FileNotFoundError, MissingHeading):
        return "missing"
    current = _digest(section)
    if current == package["source_hash"]:
        return "current"
    return "matches_package" if current == _digest(package["body"].strip("\n")) else "changed"


def _stage(root: Path, out: Path, package: dict, metadata: dict) -> str:
    if out.is_symlink():
        raise ValueError("Choose a staging directory outside the wiki")
    out = out.resolve(strict=True)
    # On case-insensitive volumes, two spellings can name the same checkout.
    if any(folder.samefile(root) for folder in (out, *out.parents)):
        raise ValueError("Choose a staging directory outside the wiki")
    body = package["body"]
    # Indent the proposed Markdown as literal text. Reviewers decide how to merge it.
    proposal = (
        "# MedinaStation wiki proposal\n\n"
        "Review the text and audience before merging into the wiki.\n\n"
        "    " + json.dumps(metadata, sort_keys=True) + "\n\n"
        "## Proposed text\n\n" + "\n".join("    " + line for line in body.split("\n")) + "\n"
    )
    path = out / f"medina-{metadata['id']}-r{metadata['revision']}.md"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    directory = os.open(out, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        # Only expose complete proposals. A concurrent export must never replace the first.
        pending = f".medina-{uuid4().hex}.tmp"
        fd = os.open(pending, flags, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(proposal)
            os.link(
                pending,
                path.name,
                src_dir_fd=directory,
                dst_dir_fd=directory,
                follow_symlinks=False,
            )
        finally:
            os.unlink(pending, dir_fd=directory)
    finally:
        os.close(directory)
    return str(path)


def run_client(args: argparse.Namespace, call) -> dict:
    if args.root is None or args.root.is_symlink() or not args.root.is_dir():
        raise ValueError("Set --root or MEDINA_WIKI to an existing wiki checkout")
    root = args.root.resolve(strict=True)
    if args.wiki_cmd in ("preview", "propose"):
        payload = _proposal(args, root)
        preview = {"address": args.address, "proposal": payload}
        digest = _digest(json.dumps(preview, sort_keys=True))
        if args.wiki_cmd == "preview":
            return {**preview, "confirm": digest}
        if digest != args.confirm:
            raise ValueError("Proposal changed or unconfirmed. Run wiki preview again")
        return call("kb_propose", args=payload, address=args.address)

    request = {"id": str(args.id)}
    if args.revision is not None:
        if not 1 <= args.revision <= 2**31 - 1:
            raise ValueError("Expected a positive revision number")
        request["revision"] = str(args.revision)
    package = call("kb_read", args=request, address=args.address)
    if not isinstance(package, dict) or package.get("id") != str(args.id):
        raise ValueError("Expected a published package revision")
    revision = package.get("revision")
    source_hash = package.get("source_hash")
    if source_hash is not None and (
        not isinstance(source_hash, str) or not re.fullmatch("[0-9a-f]{64}", source_hash)
    ):
        raise ValueError("Invalid source hash")
    if (
        type(revision) is not int
        or revision < 1
        or (args.revision is not None and revision != args.revision)
        or package.get("state") != "published"
        or not isinstance(package.get("title"), str)
        or not isinstance(package.get("source"), str)
        or package.get("hash") != _digest(_body(package.get("body")))
    ):
        raise ValueError("Expected an intact published package revision")
    result = {
        "id": str(args.id),
        "revision": revision,
        "hash": package["hash"],
        "title": package["title"],
        "source": package["source"],
        "source_hash": source_hash,
        "status": _status(root, package),
    }
    if args.wiki_cmd == "export":
        if result["status"] == "matches_package":
            raise ValueError("Wiki already matches. Refresh the citation with a new proposal")
        if result["status"] not in ("current", "unlinked"):
            raise ValueError("Upstream wiki page changed or missing. Review the new source first")
        result["path"] = _stage(root, args.out, package, result)
    return result
