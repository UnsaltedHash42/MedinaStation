"""Workstation commands for the knowledge exchange. All private text enters on stdin."""

from __future__ import annotations

import argparse
import secrets
import sys


def add_client(subs: argparse._SubParsersAction) -> None:
    for name, help_text in (
        ("kb", "propose, review and publish knowledge packages"),
        ("copy", "serve or query approved text while its owner is offline"),
        ("consult", "ask about an approved passage or review a private answer"),
    ):
        parser = subs.add_parser(name, help=help_text)
        commands = parser.add_subparsers(dest="action", required=True)
        if name == "kb":
            find = commands.add_parser("find", help="search active publications")
            find.add_argument("q", nargs="?")
            read = commands.add_parser("read", help="read current version")
            read.add_argument("id")
            read.add_argument("--revision")
            proposal = commands.add_parser("propose", help="submit text from stdin for approval")
            proposal.add_argument("--title", required=True)
            proposal.add_argument("--source", required=True)
            proposal.add_argument("--id", help="propose an edit to this package")
            proposal.add_argument("--base", default="0", help="revision being edited")
            history = commands.add_parser("history", help="owner revision log")
            history.add_argument("id")
            review = commands.add_parser("review", help="list drafts awaiting my review")
            for listing in (history, review, find):
                listing.add_argument("--limit")
                listing.add_argument("--offset")
            for action in ("draft", "publish", "reject", "restore", "withdraw", "version"):
                cmd = commands.add_parser(action)
                cmd.add_argument("id")
                cmd.add_argument("revision")
                if action == "publish":
                    cmd.add_argument("--ttl-days", default="7")
                if action == "restore":
                    cmd.add_argument("--base", required=True)
        elif name == "copy":
            for action in ("enable", "disable", "ask"):
                cmd = commands.add_parser(
                    action,
                    help="read question from stdin"
                    if action == "ask"
                    else action + " this revision",
                )
                cmd.add_argument("id")
                cmd.add_argument("revision")
        else:
            proposal = commands.add_parser("propose", help="prepare a private question from stdin")
            proposal.add_argument("id", metavar="PACKAGE")
            proposal.add_argument("revision")
            proposal.add_argument("--lines", help="select an inclusive passage, e.g. 2-4")
            proposal.add_argument("--key", dest="request_key", help="stable retry key")
            listing = commands.add_parser("list", help="recent receipts, no message bodies")
            listing.add_argument("--limit")
            listing.add_argument("--offset")
            for action, help_text in (
                ("show", "inspect one private receipt"),
                ("send", "deliver this exact proposal to the owner"),
                ("cancel", "cancel my pending question"),
                ("decline", "decline an incoming question"),
                ("answer", "release a manual reply from stdin"),
                ("resolve", "sponsor a private answer from a hosted copy instead of sending"),
                ("draft", "sponsor a private model draft for an incoming question"),
                ("approve", "release the exact reviewed model draft"),
            ):
                cmd = commands.add_parser(action, help=help_text)
                cmd.add_argument("id", metavar="RECEIPT")
                if action == "send":
                    cmd.add_argument(
                        "--allow-model",
                        help="allow the recipient to send this question and passage to this exact host model",
                    )
                if action in ("draft", "resolve"):
                    cmd.add_argument(
                        "--model", required=True, help="approve a turn on this host model"
                    )
                    cmd.add_argument(
                        "--funding", required=True, help="confirm the configured funding label"
                    )
                if action == "approve":
                    cmd.add_argument("--hash", required=True, help="draft_hash from consult show")


def run_client(args: argparse.Namespace, call):
    prefix = "qa" if args.cmd == "consult" else args.cmd
    op = prefix + "_" + args.action
    payload = {
        k: v
        for k, v in vars(args).items()
        if k not in ("cmd", "action", "address", "json") and v is not None
    }
    if op in ("kb_propose", "qa_propose", "copy_ask", "qa_answer"):
        field, limit = {"kb_propose": ("body", 6000), "qa_answer": ("answer", 4000)}.get(
            op, ("question", 500)
        )
        if sys.stdin.isatty():
            print(f"Enter {field} and finish with Ctrl-D.", file=sys.stderr)
        text = sys.stdin.read(limit + 1)
        if len(text) > limit or not text.strip():
            raise ValueError(f"{field} must contain 1–{limit} characters")
        payload[field] = text
    if op == "qa_propose" and "request_key" not in payload:
        payload["request_key"] = secrets.token_hex(16)
        print("Retry key: " + payload["request_key"], file=sys.stderr)
    return call(op, args=payload, address=args.address)
