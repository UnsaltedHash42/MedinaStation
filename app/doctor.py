"""Run one synthetic mail exchange using temporary profiles and a loopback TLS server."""

import argparse
import json
import os
import platform
import select
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from demo import demo_server, prepare

ROOT = Path(__file__).resolve().parent
CLIENT = [sys.executable, "-B", str(ROOT / "remote.py"), "--json"]
REVIEWER = "schema/sam/reviewer"


def _exchange(root: Path, passed: list[str]) -> None:
    def profile(person: str) -> dict[str, str]:
        # Keep the operator's station, workload tokens and model configuration out of this run.
        return {"HOME": str(root), "MEDINA_CLIENT": str(root / person)}

    def client(person: str, *args: str, deny: bool = False) -> dict | list:
        result = subprocess.run(
            [*CLIENT, *args],
            check=False,
            env=profile(person),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
        )
        if deny:
            if result.returncode != 1 or b"Server returned 403:" not in result.stderr:
                raise RuntimeError("Unexpected access decision")
            return {}
        result.check_returncode()
        return json.loads(result.stdout)

    with subprocess.Popen(
        [*CLIENT, "listen"],
        env=profile("sam"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    ) as listener:

        def expect(count: int) -> None:
            if not select.select([listener.stdout], [], [], 6)[0]:
                raise TimeoutError
            status = json.loads(listener.stdout.readline())
            if status.get("event") != "mail" or status.get("pending") != count:
                raise RuntimeError("Unexpected inbox count")

        try:
            expect(0)
            sent = client("alex", "ask", REVIEWER, "Which field tracks the revision?")
            expect(1)
            passed.append("live mail from Alex to Sam")
        finally:
            if listener.poll() is None:
                listener.terminate()
            try:
                listener.wait(timeout=3)
            except subprocess.TimeoutExpired:
                listener.kill()

    ticket = sent["id"]
    client("lee", "--as", REVIEWER, "inbox", deny=True)
    passed.append("Lee denied access to Sam’s mailbox")
    client("sam", "accept", ticket)
    client("sam", "reply", ticket, "revision_id")
    thread = client("alex", "thread", ticket)
    question, answer = thread["messages"]
    if (
        thread["state"] != "answered"
        or thread["sponsor"] != "sam"
        or answer["reply_to"] != question["id"]
        or answer["text"] != "revision_id"
        or client("alex", "replies") != [{"id": ticket, "reviewer": REVIEWER}]
    ):
        raise RuntimeError("Inconsistent review receipt")
    passed.append("linked answer and Sam’s sponsorship")


def check(passed: list[str]) -> None:
    with (
        TemporaryDirectory(prefix="medina-doctor-") as folder,
        socket.create_server(("127.0.0.1", 0)) as sock,
    ):
        root = Path(folder)
        prepare(root, *sock.getsockname())
        server = demo_server(root)
        server.config.log_level = "critical"
        server.config.configure_logging()
        worker = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 8
            while not server.started:
                if not worker.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("Server startup failed")
                time.sleep(0.01)
            passed.append("temporary HTTPS station")
            _exchange(root, passed)
        finally:
            server.should_exit = True
            worker.join(timeout=5)
            if worker.is_alive():
                raise RuntimeError("Server shutdown failed")


def main() -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="medina doctor", description=__doc__)
    parser.add_argument("--json", action="store_true", help="print a diagnostic summary")
    args = parser.parse_args()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    passed = []
    report = {
        "version": version,
        "python": platform.python_version(),
        "platform": platform.system(),
        "optional": {name: bool(shutil.which(name)) for name in ("omp", "hc")},
        "passed": passed,
        "ok": False,
    }
    try:
        check(passed)
        report["ok"] = True
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        # This summary can be shared. Never include exception text, paths or subprocess output.
        report["error"] = type(exc).__name__
        report["hint"] = (
            "Check temporary storage and permission to bind a loopback port.",
            "Check that local HTTPS and WebSocket connections are allowed.",
            "Lee’s access check failed. Stop the trial and investigate.",
            "Check local storage and retry the review with make -C app proof-https.",
            "Check that the temporary service stopped and its files were removed.",
        )[len(passed)]
    if args.json:
        print(json.dumps(report))
    else:
        print(f"MedinaStation {version}  /  Python {report['python']}  /  {report['platform']}")
        for name in passed:
            print(f"[PASS] {name}")
        for name, present in report["optional"].items():
            print(f"[OPTIONAL] {name} {'found' if present else 'not installed'}")
        if report["ok"]:
            print("[PASS] Local check complete. Try ./medina demo in a separate pane.")
        else:
            print(f"[FAIL] {report['error']}. {report['hint']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
