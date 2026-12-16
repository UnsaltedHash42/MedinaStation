"""Run a review through real OMP processes using a scripted loopback model."""

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4

from https_proof import REVIEWER, ROOT, WRITER, HostedExchange, temporary_host

ANSWER = "Use revision_id in the runbook (sample schema v3, section 3)."
QUESTION = "Check the field name against sample schema v3."
TOOLS = ["directory", "request", "inbox", "accept", "reply", "thread"]


def decide(messages: list[dict]) -> tuple[str, dict] | None:
    start = max(i for i, m in enumerate(messages) if m["role"] == "user")
    prompt = str(messages[start]["content"])
    outputs = [m for m in messages[start + 1 :] if m["role"] == "tool"]
    if "Station proof: ready" in prompt and not outputs:
        return "directory", {}
    if "Station proof: send" in prompt:
        if not outputs:
            return "directory", {}
        peers = json.loads(outputs[0]["content"])
        reviewer = next(a["address"] for a in peers if a["role"] == "Reviewer")
        if len(outputs) <= 2:
            # Simulate a sender retrying a request after losing the delivery receipt.
            return "request", {"to": reviewer, "question": QUESTION, "request_key": "review-v3"}
        first, duplicate = [json.loads(result["content"]) for result in outputs[1:]]
        assert first["id"] == duplicate["id"] and len(duplicate["messages"]) == 1
    elif "Station proof: review" in prompt:
        if not outputs:
            return "inbox", {}
        (review,) = json.loads(outputs[0]["content"])
        assert review["messages"][0]["text"] == QUESTION
        if len(outputs) == 1:
            return "accept", {"id": review["id"]}
        if len(outputs) == 2:
            accepted = json.loads(outputs[1]["content"])
            assert accepted["state"] == "accepted" and accepted["sponsor"] == "sam"
            return "reply", {"id": review["id"], "answer": ANSWER}
        assert json.loads(outputs[2]["content"])["messages"][-1]["text"] == ANSWER
    elif "Station proof: verify " in prompt:
        if not outputs:
            match = re.search(r"Station proof: verify ([0-9a-f-]{36})", prompt)
            return "thread", {"id": match[1]}
        thread = json.loads(outputs[0]["content"])
        assert thread["messages"][-1]["text"] == ANSWER
    return None


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_POST(self) -> None:
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if hasattr(self.server, "offered_tools"):
            tools = {t["function"]["name"] for t in request.get("tools", [])}
            self.server.offered_tools.append(tools)
        try:
            call = decide(request["messages"])
        except (AssertionError, KeyError, ValueError, StopIteration, IndexError, TypeError) as exc:
            self.server.failures.append(str(exc) or type(exc).__name__)
            call = None
        delta = {"role": "assistant", "content": "station-proof-finished"}
        if call:
            op, args = call
            delta = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "c" + uuid4().hex,
                        "type": "function",
                        "function": {"name": "station_" + op, "arguments": json.dumps(args)},
                    }
                ],
            }
        output = []
        for content, reason in [(delta, None), ({}, "tool_calls" if call else "stop")]:
            chunk = {
                "id": "fixture",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "fixture",
                "choices": [{"index": 0, "delta": content, "finish_reason": reason}],
            }
            output.append("data: " + json.dumps(chunk))
        payload = ("\n\n".join(output) + "\n\ndata: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def perform(
    root: Path, server: ThreadingHTTPServer, herdr: bool, hosted: HostedExchange | None
) -> None:
    state = hosted.state if hosted else root / "station"
    cli = [sys.executable, "-B", str(ROOT / "medina_cli.py"), "--state", str(state)]
    if not hosted:
        subprocess.run([*cli, "init"], check=True, capture_output=True)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(root),
        "TERM": "dumb",
        "NO_COLOR": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "TMPDIR": "/tmp",
    }
    config = {
        "providers": {
            "fixture": {
                "api": "openai-completions",
                "apiKey": "local-fixture",
                "baseUrl": f"http://127.0.0.1:{server.server_port}/v1",
                "models": [
                    {"id": "fixture", "name": "Fixture", "contextWindow": 128000, "maxTokens": 2048}
                ],
            }
        }
    }
    hc_env = dict(
        env,
        HC_SESSION="ms" + uuid4().hex[:8],
        XDG_STATE_HOME=str(root / "state"),
        XDG_CONFIG_HOME=str(root / "xdg-config"),
        XDG_RUNTIME_DIR=str(root / "runtime"),
    )
    (root / "runtime").mkdir(mode=0o700)

    def turn(address: str, message: str, resume: bool = False) -> None:
        person = address.split("/")[1]
        home = root / person
        cfg = home / "config"
        # OMP profile routing differs between releases. Isolate each workstation's settings.
        for folder in [cfg, home / ".omp/agent", home / ".omp/profiles/personal-peer-pilot/agent"]:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "models.yml").write_text(json.dumps(config))
        environment = dict(env, HOME=str(home), PI_CODING_AGENT_DIR=str(cfg))
        sessions = home / "sessions"
        sessions.mkdir(exist_ok=True)
        if hosted:
            environment["MEDINA_CLIENT"] = str(hosted.root / person)
            launch = [sys.executable, "-B", str(ROOT / "remote.py"), "--as", address, "open", "--"]
        else:
            launch = [*cli, "open", address]
        command = [
            *launch,
            "--model",
            "fixture/fixture",
            "--smol",
            "fixture/fixture",
            "--no-skills",
            "--no-lsp",
            "--no-pty",
            "--tools",
            ",".join("station_" + t for t in TOOLS),
            "--session-dir",
            str(sessions),
            "--max-time",
            "45",
        ]
        if resume:
            command.append("--continue")
        command += ["-p", message]
        if herdr:
            log = root / ("herdr-" + uuid4().hex + ".log")
            command = [
                "hc",
                "run",
                "--no-parent",
                "--timeout",
                "60",
                "--",
                "/usr/bin/env",
                "-i",
                *[f"{k}={v}" for k, v in environment.items()],
                "/bin/sh",
                "-c",
                'log=$1; shift; exec "$@" >"$log" 2>&1',
                "proof",
                str(log),
                *command,
            ]
        result = subprocess.run(
            command,
            check=False,
            cwd=root,
            env=hc_env if herdr else environment,
            capture_output=True,
            text=True,
            timeout=75,
        )
        output = log.read_text() if herdr and log.exists() else result.stdout
        if result.returncode or "station-proof-finished" not in output or server.failures:
            raise RuntimeError(
                f"OMP proof failed (exit {result.returncode}): {output[-1600:]} {result.stderr[-1500:]} {server.failures}"
            )

    try:
        turn(REVIEWER, "Station proof: ready")
        with closing(sqlite3.connect(state / "station.db")) as registry:
            (first_reviewer_session,) = registry.execute("SELECT id FROM sessions").fetchone()
        print("Reviewer OMP process exited.", flush=True)
        turn(WRITER, "Station proof: send")

        def board() -> list[dict]:
            if hosted:
                writer = hosted.client("alex", "team")
                reviewer = hosted.client("sam", "team")
                assert writer["actor"]["principal"] == "alex"
                assert reviewer["actor"]["principal"] == "sam"
                assert writer["requests"] == reviewer["requests"]
                return writer["requests"]
            return json.loads(subprocess.check_output([*cli, "team", "--json"]))["requests"]

        (queued,) = board()
        assert (
            queued["state"] == "requested"
            and len(queued["messages"]) == 1
            and queued["sponsor"] is None
        )
        turn(REVIEWER, "Station proof: review", resume=True)
        (answered,) = board()
        turn(WRITER, "Station proof: verify " + answered["id"], resume=True)
        assert answered["id"] == queued["id"]
        assert (answered["requester"], answered["reviewer"]) == (WRITER, REVIEWER)
        assert answered["state"] == "answered" and answered["sponsor"] == "sam"
        if hosted:
            assert queued["requested_by"] == "alex" and queued["accepted_by"] is None
            assert (answered["requested_by"], answered["accepted_by"]) == ("alex", "sam")
        assert (
            len(answered["messages"]) == 2
            and answered["messages"][0]["sender"] == WRITER
            and answered["messages"][1]["sender"] == REVIEWER
            and answered["messages"][1]["reply_to"] == answered["messages"][0]["id"]
        )
        with closing(sqlite3.connect(state / "station.db")) as registry:
            bound_sessions = {row[0] for row in registry.execute("SELECT id FROM sessions")}
            sender, reviewer = registry.execute(
                "SELECT sender_session,reviewer_session FROM requests WHERE id=?", (answered["id"],)
            ).fetchone()
        assert reviewer == first_reviewer_session
        assert bound_sessions == {sender, reviewer}
        assert len(bound_sessions) == 2
        if hosted:
            assert all(
                key not in row
                for row in (queued, answered)
                for key in ("sender_session", "reviewer_session")
            )
            print(f"Verified HTTPS thread {answered['id']} from alex to sam.")
        else:
            assert answered["sender_session"] == queued["sender_session"] == sender
            assert answered["reviewer_session"] == reviewer
            print(subprocess.check_output([*cli, "team", "--once"], text=True))
        print(
            "PASS: offline review, duplicate send, resumed OMP sessions, sponsor and linked reply. Scripted model."
        )
    finally:
        if herdr:
            subprocess.run(
                ["hc", "server", "stop"],
                check=True,
                env=hc_env,
                cwd=root,
                capture_output=True,
                timeout=20,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--herdr",
        action="store_true",
        help="run each OMP process inside a disposable Herdr Core session",
    )
    parser.add_argument(
        "--hosted", action="store_true", help="run both OMP clients against a disposable HTTPS host"
    )
    options = parser.parse_args()
    if not __debug__:
        sys.exit("Run this proof with Python assertions enabled.")
    if not shutil.which("omp") or (options.herdr and not shutil.which("hc")):
        sys.exit("Install OMP (and hc for --herdr) first.")
    with (
        temporary_host() if options.hosted else nullcontext() as host,
        TemporaryDirectory(prefix="ms-", dir="/tmp") as temp,
        ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as srv,
    ):
        srv.failures = []
        Thread(target=srv.serve_forever, daemon=True).start()
        try:
            perform(Path(temp), srv, options.herdr, host)
        finally:
            srv.shutdown()
