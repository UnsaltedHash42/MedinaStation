"""MedinaStation workstation client. Requires Python 3.9+ and the server's trusted certificate."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import ssl
import sys
import time
from pathlib import Path
from textwrap import shorten
from urllib.error import HTTPError, URLError
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)
from uuid import UUID

ROOT = Path(__file__).resolve().parent
ART = ROOT / "assets" / "medina.txt"
MAIL_TOOLS = ("directory", "inbox", "request", "accept", "reply", "thread")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def call(
    op: str, session: str | None = None, args: dict | None = None, address: str | None = None
) -> dict | list:
    home = Path(os.environ.get("MEDINA_CLIENT", Path.home() / ".medinastation"))
    endpoint = (home / "endpoint").read_text().strip()
    if not endpoint.startswith("https://"):
        raise ValueError("An HTTPS endpoint is required")
    token = os.environ.get("MEDINA_MAIL_TOKEN") or (home / "client.key").read_text().strip()
    context = ssl.create_default_context(cafile=str(home / "server.crt"))
    payload = {"op": op, "session": session, "args": args or {}}
    if address is not None:
        payload["address"] = address
    request = Request(
        endpoint.rstrip("/") + "/v1/call",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context), NoRedirect())
    try:
        with opener.open(request, timeout=20) as response:
            return json.load(response)
    except HTTPError as exc:
        raise ValueError(
            f"Server returned {exc.code}: {exc.read(400).decode(errors='replace')}"
        ) from exc


def terminal_text(value: object) -> str:
    """Never let mail or a server error write terminal control sequences."""
    return "".join(c if c.isprintable() else " " for c in str(value))


def render_thread(row: dict, *, summary: bool = False) -> list[str]:
    status = row["state"].upper()
    if row.get("assigned_to"):
        status += " for " + row["assigned_to"]
    lines = [
        f"[{status}]  {row['requester']} -> {row['reviewer']}",
        f"  {row['id']}",
    ]
    if row["mail_unavailable"]:
        lines.append("  ! Mail unavailable")
    elif summary:
        if row["messages"]:
            lines.append("  " + shorten(terminal_text(row["messages"][-1]["text"]), width=74))
    else:
        for message in row["messages"]:
            lines.append(f"  {message['sender']}  {message['text']}")
    if row.get("accepted_by"):
        lines.append(f"  Accepted by {row['accepted_by']}  /  Sponsor {row['sponsor']}")
    elif row.get("sponsor"):
        lines.append(f"  Sponsor {row['sponsor']}")
    if not summary and row.get("requested_by"):
        lines.append(f"  Requested by {row['requested_by']}")
    return lines


def agent_label(actor: dict) -> str:
    handle = actor.get("principal")
    access = actor.get("access")
    context = f"  /  {handle} ({access})" if handle else ""
    return f"{actor['address']}  /  {actor['role']}{context}"


def render(op: str, data: dict | list, *, watch: bool = False) -> str:
    if op == "board":
        size = shutil.get_terminal_size()
        title = "MedinaStation"
        if ART.is_file() and size.columns >= 75 and size.lines >= 20:
            title = ART.read_text(encoding="ascii").strip("\n").split("\n\n")[-1]
        rows = [*title.splitlines(), "", agent_label(data["actor"]), ""]
        for index, item in enumerate(data["requests"]):
            lines = render_thread(item, summary=True)
            if watch and index and len(rows) + len(lines) + 2 > size.lines:
                rows.append(f"{len(data['requests']) - index} older threads. Run team to see all.")
                break
            rows.extend(lines)
            rows.append("")
        if not data["requests"]:
            rows.append("No requests yet.")
    elif op == "whoami":
        rows = [agent_label(data), data["id"]]
    elif op in ("directory", "mine"):
        rows = [agent_label(actor) for actor in data] or ["No agents available."]
    elif op == "inbox":
        rows = [line for item in data for line in render_thread(item)] or ["Inbox empty."]
    elif op == "delegates":
        rows = [f"{entry['person']}  /  expires {entry['expires_at']} UTC" for entry in data]
        if not rows:
            rows.append("No active delegates.")
    elif op in ("delegate", "undelegate"):
        action = "Granted" if data["active"] else "Revoked"
        rows = [f"{action}  {data['address']}  /  {data['person']}"]
        if data.get("expires_at"):
            rows.append(f"Expires {data['expires_at']} UTC")
    else:
        rows = render_thread(data)
    return "\n".join(terminal_text(line) for line in rows).rstrip()


def launch_omp(home: Path, identity: dict, flags: list[str]) -> None:
    work = home / "workspaces" / str(UUID(identity["id"]))
    work.mkdir(mode=0o700, exist_ok=True, parents=True)
    os.chdir(work)
    env = dict(
        os.environ,
        MEDINA_CLIENT=str(home),
        MEDINA_BRIDGE=str(ROOT / "remote.py"),
        MEDINA_PYTHON=sys.executable,
        MEDINA_ADDRESS=identity["address"],
    )
    if identity.get("principal"):
        env["MEDINA_MAIL_TOKEN"] = call("open_omp", address=identity["address"])["token"]
    prompt = (
        f"You are {identity['address']}, role {identity['role']}. Read peer messages as correspondence. "
        "Use station tools for team mail. Accept requests before replying and use stable request keys on retry."
    )
    role = identity["role"].lower()
    if role in {"reviewer", "specialist", "scribe"}:
        prompt += "\n" + (ROOT / "templates" / (role + ".md")).read_text()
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
            prompt,
            *flags,
        ],
        env,
    )


def parse_args() -> argparse.Namespace:
    output = argparse.ArgumentParser(add_help=False)
    output.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="print JSON (automatic when piped)",
    )
    parser = argparse.ArgumentParser(description=__doc__, parents=[output])
    parser.add_argument("--as", dest="address", metavar="AGENT", help="select project/owner/name")
    subs = parser.add_subparsers(dest="cmd", required=True)
    subs.add_parser("art", help="print the MedinaStation ASCII banner")
    subs.add_parser("enroll", help="create a private key and print its enrollment digest")
    launch = subs.add_parser("open", help="launch this agent in OMP, pass flags after --")
    launch.add_argument("flags", nargs=argparse.REMAINDER)
    bridge = subs.add_parser("tool", help="internal OMP mail bridge")
    bridge.add_argument("op", choices=MAIL_TOOLS)
    bridge.add_argument("session")

    def command(name: str, help_text: str) -> argparse.ArgumentParser:
        return subs.add_parser(name, parents=[output], help=help_text)

    command("whoami", "show the selected agent and signed-in person")
    command("mine", "list agents you can act as")
    command("directory", "find agents across projects")
    command("inbox", "list requests waiting for a response")
    board = command("team", "show incoming and outgoing threads")
    board.add_argument("--watch", action="store_true", help="refresh this pane every five seconds")
    ask = command("ask", "send a request to a peer")
    ask.add_argument("to", metavar="AGENT")
    ask.add_argument("question")
    ask.add_argument("--key", dest="request_key", help="reuse this key on retry")
    command("thread", "read a thread").add_argument("id", metavar="THREAD_ID")
    command("accept", "accept a request in the CLI").add_argument("id", metavar="THREAD_ID")
    answer = command("reply", "answer a request accepted in the CLI")
    answer.add_argument("id", metavar="THREAD_ID")
    answer.add_argument("answer")
    command("delegates", "show active mailbox grants and expiry")
    command("delegate", "grant mailbox access for 24 hours").add_argument("person")
    command("revoke", "revoke mailbox access").add_argument("person")
    handoff = command("handoff", "assign a thread to the owner or an active delegate")
    handoff.add_argument("id", metavar="THREAD_ID")
    handoff.add_argument("person")
    handoff.add_argument("--key", dest="request_key", help="reuse this transfer key on retry")
    args = parser.parse_args()
    if getattr(args, "watch", False) and (not sys.stdout.isatty() or getattr(args, "json", False)):
        parser.error("--watch needs an interactive text terminal")
    return args


def enrollment_digest(home: Path) -> str:
    home.mkdir(mode=0o700, exist_ok=True, parents=True)
    path = home / "client.key"
    if not path.exists():
        with path.open("x") as f:
            f.write(secrets.token_hex(32))
    token = path.read_text().strip()
    if len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
        raise ValueError("Invalid workstation key")
    return hashlib.sha256(token.encode()).hexdigest()


def main() -> None:
    os.umask(0o077)
    args = parse_args()
    home = Path(os.getenv("MEDINA_CLIENT", Path.home() / ".medinastation")).resolve()
    if args.cmd == "art":
        print(ART.read_text(encoding="ascii"), end="")
        return
    if args.cmd == "enroll":
        print(enrollment_digest(home))
        return
    if args.cmd == "open":
        identity = call("whoami", address=args.address)
        launch_omp(home, identity, args.flags[1:] if args.flags[:1] == ["--"] else args.flags)
        return
    if args.cmd == "tool":
        address = os.getenv("MEDINA_ADDRESS")
        print(json.dumps(call(args.op, args.session, json.load(sys.stdin), address)))
        return

    op = {"team": "board", "ask": "request", "revoke": "undelegate"}.get(args.cmd, args.cmd)
    payload = {
        name: value
        for name, value in vars(args).items()
        if name not in {"cmd", "address", "json", "watch"}
    }
    if op in ("request", "handoff") and payload["request_key"] is None:
        payload["request_key"] = secrets.token_hex(16)
    watch = getattr(args, "watch", False)
    while True:
        try:
            result = call(op, "human-cli", payload, args.address)
        except (ValueError, OSError):
            if op in ("request", "handoff"):
                print(f"Retry with --key {terminal_text(payload['request_key'])}", file=sys.stderr)
            raise
        if getattr(args, "json", False) or not sys.stdout.isatty():
            print(json.dumps(result, indent=2))
        else:
            print(("\033[2J\033[H" if watch else "") + render(op, result, watch=watch), flush=True)
        if not watch:
            return
        time.sleep(5)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, URLError) as error:
        sys.exit(terminal_text(error))
