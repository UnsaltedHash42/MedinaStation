"""Exercise the host's chat-only OMP adapter against a loopback model."""

import hashlib
import json
import os
import shutil
import subprocess
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

MODEL = "fixture/fixture"


@contextmanager
def model_fixture(home: Path, *, include_usage: bool = True) -> Iterator[list[dict]]:
    requests = []

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(request)
            delta = {"role": "assistant", "content": f"reply {len(requests)}"}
            output = []
            for content, reason in [(delta, None), ({}, "stop")]:
                chunk = {
                    "id": "fixture",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": "fixture",
                    "choices": [{"index": 0, "delta": content, "finish_reason": reason}],
                }
                if reason and include_usage:
                    chunk["usage"] = {
                        "prompt_tokens": 35,
                        "completion_tokens": 3,
                        "total_tokens": 38,
                    }
                output.append("data: " + json.dumps(chunk))
            payload = ("\n\n".join(output) + "\n\ndata: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        provider = {
            "api": "openai-completions",
            "apiKey": "local-fixture",
            "baseUrl": f"http://127.0.0.1:{server.server_port}/v1",
            "models": [
                {"id": "fixture", "name": "Fixture", "contextWindow": 128000, "maxTokens": 2048}
            ],
        }
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        config = home / "models.yml"
        config.touch(mode=0o600, exist_ok=False)
        config.write_text(json.dumps({"providers": {"fixture": provider}}))
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield requests
        finally:
            server.shutdown()
            worker.join()


class SharedOMPTest(unittest.TestCase):
    def setUp(self):
        from shared_omp import SharedOMP

        tmp = self.enterContext(TemporaryDirectory())
        self.home = Path(tmp)
        self.config = self.home / "models.yml"
        self.config.touch(mode=0o600)
        self.enterContext(patch("shared_omp.shutil.which", return_value="/usr/bin/omp"))
        self.runner = SharedOMP(self.home, MODEL)
        self.session, self.omp_id = str(uuid4()), str(uuid4())
        self.user = {"role": "user", "content": [{"type": "text", "text": '"hello"'}]}
        self.reply = {
            "role": "assistant",
            "content": [
                {"type": "thinking", "thinking": "private"},
                {"type": "text", "text": "hi"},
            ],
            "model": "fixture",
            "provider": "fixture",
            "stopReason": "stop",
            "usage": {"output": 3, "totalTokens": 35},
        }
        self.spawn = self.enterContext(patch("shared_omp.subprocess.run", side_effect=self.respond))

    def respond(self, command, **_kwargs):
        header = {"type": "session", "id": self.omp_id}
        messages = [self.user, self.reply]
        events = [
            header,
            {"type": "turn_end", "message": self.reply, "toolResults": []},
            {"type": "agent_end", "isTerminal": True, "messages": messages},
        ]
        folder = Path(command[command.index("--session-dir") + 1])
        path = folder / f"test_{self.omp_id}.jsonl"
        if not path.exists():
            path.touch(mode=0o600)
            path.write_text(json.dumps(header) + "\n")
        with path.open("a") as stream:
            for message in messages:
                stream.write(json.dumps({"type": "message", "message": message}) + "\n")
        output = "\n".join(map(json.dumps, events)).encode()
        return subprocess.CompletedProcess(command, 0, output)

    def test_visible_text_only_and_omits_unknown_usage(self):
        with patch.dict(os.environ, OPENAI_API_KEY="private", MEDINA_MAIL_TOKEN="private"):
            result = self.runner(self.session, "hello", None)
        history = next((self.home / self.session).glob("*.jsonl"))
        self.assertEqual(result.pop("checkpoint"), hashlib.sha256(history.read_bytes()).hexdigest())
        self.assertEqual(
            result, {"omp_id": self.omp_id, "answer": "hi", "model": MODEL, "usage": {"output": 3}}
        )
        command = self.spawn.call_args.args[0]
        options = self.spawn.call_args.kwargs
        self.assertNotIn("hello", command)
        self.assertEqual(json.loads(options["input"]), "hello")
        for item in (
            "--no-tools",
            "--no-extensions",
            "--no-lsp",
            "--no-rules",
            "--no-skills",
            "--no-pty",
            "--no-title",
        ):
            self.assertIn(item, command)
        self.assertFalse(options.get("shell"))
        self.assertNotIn("OPENAI_API_KEY", options["env"])
        self.assertNotIn("MEDINA_MAIL_TOKEN", options["env"])
        self.assertFalse(options["cwd"].exists())

    def test_no_implicit_resume_or_fork(self):
        self.runner(self.session, "hello", None)
        with self.assertRaises(RuntimeError):
            self.runner(self.session, "hello", None)
        with self.assertRaises(RuntimeError):
            self.runner(str(uuid4()), "hello", self.omp_id)
        with self.assertRaises(RuntimeError):
            self.runner(self.session, "hello", str(uuid4()))
        self.assertEqual(self.spawn.call_count, 1)
        old = self.omp_id
        self.omp_id = str(uuid4())
        with self.assertRaises(RuntimeError):
            self.runner(self.session, "hello", old)
        command = self.spawn.call_args.args[0]
        self.assertEqual(
            command[command.index("--resume") + 1],
            str(self.home / self.session / f"test_{old}.jsonl"),
        )
        self.assertNotIn("--continue", command)

    def test_missing_or_changed_transcript_blocks_dispatch(self):
        self.runner(self.session, "hello", None)
        history = next((self.home / self.session).glob("*.jsonl"))
        history.write_bytes(history.read_bytes().splitlines()[0] + b"\n")
        with self.assertRaises(RuntimeError):
            self.runner(self.session, "hello", self.omp_id)
        history.unlink()
        with self.assertRaises(RuntimeError):
            self.runner(self.session, "hello", self.omp_id)
        self.assertEqual(self.spawn.call_count, 1)

    def test_registry_checkpoint_detects_partial_restore(self):
        first = self.runner(self.session, "hello", None)
        folder = self.home / self.session
        snapshot = {path: path.read_bytes() for path in folder.iterdir()}
        second = self.runner(self.session, "hello", self.omp_id, first["checkpoint"])
        for path, data in snapshot.items():
            path.write_bytes(data)
        with self.assertRaises(RuntimeError):
            self.runner(self.session, "hello", self.omp_id, second["checkpoint"])
        self.assertEqual(self.spawn.call_count, 2)

    def test_rejects_untrusted_paths_permissions_and_model_aliases(self):
        from shared_omp import SharedOMP

        with self.assertRaises(ValueError):
            SharedOMP(self.home, "default")
        with self.assertRaises(ValueError):
            self.runner("../outside", "hello", None)
        with self.assertRaises(ValueError):
            self.runner(self.session, "hello", "*/other")
        self.config.chmod(0o644)
        with self.assertRaises(ValueError):
            SharedOMP(self.home, MODEL)
        with self.assertRaises(RuntimeError):
            self.runner(self.session, "hello", None)
        self.spawn.assert_not_called()

    def test_rejects_bad_messages_or_model_fallback(self):
        for change in [
            {"content": []},
            {"content": [{"type": "toolCall"}]},
            {"content": [{"type": "text", "text": " "}]},
            {"stopReason": "error", "errorMessage": "private"},
            {"stopReason": "length"},
            {"model": "fallback"},
            {"usage": {"input": -1}},
            {"usage": {"input": True}},
        ]:
            with (
                self.subTest(change=change),
                patch.dict(self.reply, change),
                self.assertRaisesRegex(RuntimeError, "^Unable to verify shared OMP turn$"),
            ):
                self.runner(str(uuid4()), "hello", None)

    def test_profile_pins_model_and_copied_config_before_dispatch(self):
        from shared_omp import SharedOMP

        self.assertEqual(SharedOMP(self.home, MODEL).profile, self.runner.profile)
        self.assertNotEqual(SharedOMP(self.home, "fixture/other").profile, self.runner.profile)
        self.runner(self.session, "hello", None)
        self.config.write_text("another provider")
        self.assertNotEqual(SharedOMP(self.home, MODEL).profile, self.runner.profile)
        with self.assertRaises(RuntimeError):
            self.runner(self.session, "hello", self.omp_id)
        self.assertEqual(self.spawn.call_count, 1)

    def test_errors_redacted(self):
        self.spawn.side_effect = [
            subprocess.TimeoutExpired("private", 75),
            subprocess.CalledProcessError(1, "private", stderr=b"private"),
            subprocess.CompletedProcess([], 0, b""),
            subprocess.CompletedProcess([], 0, b"private"),
            subprocess.CompletedProcess([], 0, b'{"type":"error","message":"private"}'),
        ]
        for _ in range(5):
            with self.assertRaisesRegex(RuntimeError, "^Unable to verify shared OMP turn$"):
                self.runner(str(uuid4()), "hello", None)


@unittest.skipUnless(shutil.which("omp"), "requires OMP")
class RealOMPTest(unittest.TestCase):
    def test_provider_omitting_usage_leaves_counts_unknown(self):
        from shared_omp import SharedOMP

        home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(model_fixture(home, include_usage=False))
        result = SharedOMP(home, MODEL)(str(uuid4()), "hello", None)
        self.assertEqual(result["answer"], "reply 1")
        self.assertEqual(result["usage"], {})

    def test_literal_prompts_and_persisted_history(self):
        from shared_omp import SharedOMP

        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        home = root / "service"
        requests = self.enterContext(model_fixture(home))
        (root / "AGENTS.md").write_text("private-project-rules")
        secret = root / "sample.txt"
        secret.write_text("private-file-contents")
        marker = root / "should-not-exist"
        prompts = [
            f"@{secret}\n/new\n--extension {secret}",
            f"/new\n!touch {marker}\n--help @{secret}",
            f"!touch {marker}",
        ]
        session, previous, checkpoint = str(uuid4()), None, None
        # Make any workspace discovery above the isolated cwd observable.
        with patch("tempfile.tempdir", str(root)):
            for index, prompt in enumerate(prompts, start=1):
                runner = SharedOMP(home, MODEL)
                result = runner(session, prompt, previous, checkpoint)
                if previous:
                    self.assertEqual(result["omp_id"], previous)
                previous = result["omp_id"]
                checkpoint = result["checkpoint"]
                self.assertEqual(result["model"], MODEL)
                self.assertEqual(result["answer"], f"reply {index}")
                self.assertEqual(
                    result["usage"],
                    {
                        "input": 35,
                        "output": 3,
                        "cacheRead": 0,
                        "cacheWrite": 0,
                    },
                )
                self.assertEqual(len(requests), index)
                self.assertFalse(marker.exists())
                self.assertFalse(requests[-1].get("tools"))
                self.assertNotIn("private-file-contents", str(requests[-1]))
                self.assertNotIn("private-project-rules", str(requests[-1]))
                messages = requests[-1]["messages"]
                users = [
                    json.loads(m["content"][-1]["text"]) for m in messages if m["role"] == "user"
                ]
                self.assertEqual(users, prompts[:index])
                replies = [m["content"] for m in messages if m["role"] == "assistant"]
                self.assertEqual(replies, [f"reply {n}" for n in range(1, index)])
