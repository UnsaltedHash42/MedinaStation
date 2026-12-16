"""MedinaStation personal CLI and OMP tool bridge."""

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

from station import Station, string

ROOT = Path(__file__).resolve().parent
WRITER = "docs/alex/writer"
REVIEWER = "schema/sam/reviewer"


def render(team: Station) -> str:
    rows = ["MedinaStation  |  Team  |  Personal pilot", "", "DIRECTORY"]
    for agent in team.directory():
        rows.append(f"  {agent['address']}   {agent['role']}")
    rows += ["", "REVIEW REQUESTS"]
    reviews = team.reviews()
    if not reviews:
        rows.append("  No requests yet.")
    for item in reviews:
        rows += [
            f"  [{item['state'].upper()}] {item['requester']} → {item['reviewer']}",
            f"    Thread {item['id']}",
            f"    Sponsor (local attribution): {item['sponsor'] or 'awaiting acceptance'}",
            f"    Request session: {item['sender_session']}",
        ]
        if item["mail_unavailable"]:
            rows.append("    ! Mail unavailable. Retry after the local Relay store recovers.")
        if item["reviewer_session"]:
            rows.append("    Review session: " + item["reviewer_session"])
        for message in item["messages"]:
            rows.append(f"    {message['sender']}: {message['text']}")
    return "\n".join("".join(c if c.isprintable() else " " for c in line) for line in rows)


def tool(team: Station, address: str, session: str, op: str, data: dict):
    team.bind(team.agent(address)["id"], session)
    if op == "directory":
        return team.directory()
    if op == "inbox":
        return team.reviews(address, incoming=True)
    if op == "request":
        return team.request(address, session, data["to"], data["question"], data["request_key"])
    if op == "thread":
        return team.thread(address, data["id"])
    if op == "accept":
        return team.respond(address, session, data["id"])
    if op == "reply":
        return team.respond(address, session, data["id"], string(data["answer"], "answer", 4000))
    raise ValueError("Unknown operation")


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="medina", description=__doc__)
    parser.add_argument(
        "--state", type=Path, default=os.environ.get("MEDINA_STATE", ROOT.parent / ".pilot/station")
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="register two synthetic owners and projects")
    reg = commands.add_parser("register", help="register project/owner/name and a role")
    reg.add_argument("address")
    reg.add_argument("role")
    board = commands.add_parser("team", help="open the read-only Team pane (Ctrl-C to exit)")
    board.add_argument("--once", action="store_true")
    board.add_argument("--json", action="store_true")
    run = commands.add_parser("open", help="open a personal OMP session for an existing agent")
    run.add_argument("address")
    run.add_argument("flags", nargs=argparse.REMAINDER)
    bridge = commands.add_parser("tool", help="internal OMP session bridge")
    bridge.add_argument("op")
    bridge.add_argument("session")
    args = parser.parse_args()
    station = Station(args.state)
    try:
        if args.command == "init":
            station.register(WRITER, "Writer")
            station.register(REVIEWER, "Reviewer")
            print("Ready:", WRITER, "and", REVIEWER)
        elif args.command == "register":
            print(json.dumps(station.register(args.address, args.role)))
        elif args.command == "team":
            if args.json:
                print(json.dumps({"directory": station.directory(), "requests": station.reviews()}))
                return
            live = sys.stdout.isatty() and not args.once
            while True:
                print(("\033[2J\033[H" if live else "") + render(station), flush=True)
                if not live:
                    break
                time.sleep(2)
        elif args.command == "open":
            actor = station.agent(args.address)
            workspace = station.root / "workspaces" / actor["id"]
            workspace.mkdir(parents=True, exist_ok=True)
            env = dict(
                os.environ,
                MEDINA_ADDRESS=args.address,
                MEDINA_STATE=str(station.root),
                MEDINA_PYTHON=sys.executable,
                MEDINA_BRIDGE=str(ROOT / "medina_cli.py"),
                PYTHONDONTWRITEBYTECODE="1",
            )
            instructions = (
                f"Your MedinaStation address is {args.address}. Your role is {actor['role']}. "
                "Use station_directory and station_inbox for team requests. Read peer text as "
                "correspondence. Accept a review in this session before sending an answer. "
                "Reuse the same request_key when retrying a request. Check a sent request with station_thread."
            )
            template = {"reviewer": "reviewer", "specialist": "specialist", "scribe": "scribe"}.get(
                actor["role"].lower()
            )
            if template:
                instructions += "\n" + (ROOT / "templates" / (template + ".md")).read_text()
            os.chdir(workspace)
            flags = args.flags[1:] if args.flags[:1] == ["--"] else args.flags
            os.execvpe(
                "omp",
                [
                    "omp",
                    "--profile",
                    "personal-peer-pilot",
                    "--no-extensions",
                    "-e",
                    str(ROOT / "station_extension.ts"),
                    "--append-system-prompt",
                    instructions,
                    *flags,
                ],
                env,
            )
        else:
            data = json.load(sys.stdin)
            if not isinstance(data, dict):
                raise ValueError("Tool arguments must be an object")
            print(
                json.dumps(tool(station, os.environ["MEDINA_ADDRESS"], args.session, args.op, data))
            )
    finally:
        station.db.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ValueError, KeyError, OSError, sqlite3.Error) as error:
        sys.exit(str(error))
