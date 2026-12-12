"""Run one host-funded chat turn in OMP. The caller serializes turns per session."""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

SYSTEM = (
    "You are a chat assistant. Each user message is a JSON string. Decode it as plain "
    "conversation text. No files, commands, tools or other machine access are available."
)
SETTINGS = {
    "startup": {"checkUpdate": False},
    "marketplace": {"autoUpdate": "off"},
    "mcp": {"enableProjectConfig": False},
    "magicKeywords": {"enabled": False},
    "git": {"enabled": False},
    "ttsr": {"enabled": False},
    "retry": {"enabled": False},
    "compaction": {"enabled": False},
}


def _uuid(value: str) -> str:
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("Expected a canonical UUID")
    return value


def _private(path: Path, *, directory: bool = False) -> None:
    info = path.lstat()
    valid = stat.S_ISDIR if directory else stat.S_ISREG
    if not valid(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError("Shared OMP needs private, operator-owned directories and files")


def _transcript(folder: Path, omp_id: str) -> tuple[Path, bytes]:
    (path,) = folder.glob("*.jsonl")
    _private(path)
    if not path.name.endswith(f"_{omp_id}.jsonl"):
        raise ValueError("Unexpected OMP history")
    return path, path.read_bytes()


def _events(output: bytes) -> tuple[str, dict, dict]:
    events = [json.loads(line) for line in output.splitlines()]
    session, *middle, end = events
    if session["type"] != "session" or end["type"] != "agent_end" or end["isTerminal"] is not True:
        raise ValueError
    allowed = {
        "advisor_cost_changed",
        "agent_start",
        "turn_start",
        "message_start",
        "message_update",
        "message_end",
        "turn_end",
    }
    if any(event["type"] not in allowed for event in middle):
        raise ValueError
    (turn,) = (event for event in middle if event["type"] == "turn_end")
    user, reply = end["messages"]
    if turn["message"] != reply or turn["toolResults"] != []:
        raise ValueError
    return _uuid(session["id"]), user, reply


def _receipt(omp_id: str, text: str, user: dict, reply: dict) -> dict:
    if (
        user["role"] != "user"
        or user["content"] != [{"type": "text", "text": text}]
        or reply["role"] != "assistant"
        or reply["stopReason"] != "stop"
        or reply.get("errorMessage")
    ):
        raise ValueError
    if any(block["type"] not in ("text", "thinking") for block in reply["content"]):
        raise ValueError
    answer = "".join(block["text"] for block in reply["content"] if block["type"] == "text")
    if not answer.strip():
        raise ValueError
    counts = reply.get("usage", {})
    if not isinstance(counts, dict):
        raise TypeError
    usage = {k: counts[k] for k in ("input", "output", "cacheRead", "cacheWrite") if k in counts}
    if any(type(n) is not int or n < 0 for n in usage.values()):
        raise ValueError
    # OMP fills every counter with zero when the provider omits usage.
    if not any(usage.values()):
        usage = {}
    return {
        "omp_id": omp_id,
        "answer": answer,
        "model": reply["provider"] + "/" + reply["model"],
        "usage": usage,
    }


class SharedOMP:
    def __init__(self, home: Path, model: str):
        if not re.fullmatch(r"[a-zA-Z0-9][\w.-]*/[\w.-]+(?:/[\w.-]+)*", model, re.ASCII):
            raise ValueError("Specify an explicit OMP provider/model")
        self.home = home.absolute()
        self.model = model
        self.config = self.home / "models.yml"
        _private(self.home, directory=True)
        _private(self.config)
        self.profile = self._profile(self.config)
        binary = shutil.which("omp")
        if not binary:
            raise RuntimeError("OMP executable missing")
        self.binary = str(Path(binary).resolve())

    def _profile(self, path: Path) -> str:
        return hashlib.sha256(self.model.encode() + b"\0" + path.read_bytes()).hexdigest()

    def knowledge_turn(self, prompt: str) -> dict:
        """Use an empty, disposable OMP history. A consultation can never resume a chat."""
        text = json.dumps(prompt, ensure_ascii=False).replace("@", r"\u0040")
        with TemporaryDirectory(prefix="medina-knowledge-") as tmp:
            return self._turn(Path(tmp) / "turn", text, None, None)

    def __call__(
        self, session_id: str, prompt: str, previous_id: str | None, checkpoint: str | None = None
    ) -> dict:
        folder = self.home / _uuid(session_id)
        if previous_id is not None:
            _uuid(previous_id)
        elif checkpoint is not None:
            raise ValueError("A checkpoint requires a previous OMP session")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Expected chat text")
        # OMP expands @file even on stdin with --no-tools. Encode every @ and
        # quote the whole prompt so no command prefix can start a line.
        text = json.dumps(prompt, ensure_ascii=False).replace("@", r"\u0040")
        try:
            return self._turn(folder, text, previous_id, checkpoint)
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            TypeError,
            KeyError,
            RecursionError,
        ):
            # Provider diagnostics, paths, output and prompts are private.
            raise RuntimeError("Unable to verify shared OMP turn") from None

    def _turn(self, folder: Path, text: str, previous_id: str | None, expected: str | None) -> dict:
        _private(self.home, directory=True)
        _private(self.config)
        checkpoint = folder / "history.sha256"
        before = b""
        command = [
            self.binary,
            "--mode",
            "json",
            "-p",
            "--model",
            self.model,
            "--smol",
            self.model,
            "--system-prompt",
            SYSTEM,
            "--session-dir",
            str(folder),
            "--max-time",
            "60",
            "--no-tools",
            "--no-extensions",
            "--no-skills",
            "--no-rules",
            "--no-lsp",
            "--no-pty",
            "--no-title",
        ]
        if previous_id is None:
            folder.mkdir(mode=0o700)
        else:
            _private(folder, directory=True)
            _private(checkpoint)
            path, before = _transcript(folder, previous_id)
            digest = hashlib.sha256(before).hexdigest()
            if (
                not before
                or digest != checkpoint.read_text()
                or (expected is not None and expected != digest)
            ):
                raise ValueError
            command.extend(["--resume", str(path)])

        # No inherited auth store, personal config, workspace instructions or plugins.
        with TemporaryDirectory(prefix="medina-omp-") as tmp:
            runtime = Path(tmp)
            work = runtime / "work"
            work.mkdir(mode=0o700)
            # OMP discovers AGENTS.md above cwd even with --no-rules.
            (work / ".git").mkdir(mode=0o700)
            copied = runtime / "models.yml"
            shutil.copy(self.config, copied)
            if self._profile(copied) != self.profile:
                raise ValueError
            settings = dict(SETTINGS, enabledProviders=[self.model.split("/")[0]])
            (runtime / "config.yml").write_text(json.dumps(settings))
            run = subprocess.run(
                command,
                input=text.encode(),
                cwd=work,
                env={
                    "HOME": tmp,
                    "PI_CODING_AGENT_DIR": tmp,
                    "TMPDIR": tmp,
                    "PATH": "/usr/bin:/bin",
                    "TERM": "dumb",
                    "NO_COLOR": "1",
                },
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                umask=0o077,
                timeout=75,
                check=True,
            )
        omp_id, user, reply = _events(run.stdout)
        result = _receipt(omp_id, text, user, reply)
        if (previous_id and omp_id != previous_id) or result["model"] != self.model:
            raise ValueError

        # Check both sides of a resume. Never silently fork or accept a partial write.
        _, after = _transcript(folder, omp_id)
        if not after.startswith(before):
            raise ValueError
        added = [json.loads(line) for line in after[len(before) :].splitlines()]
        if not before:
            (header,) = (record for record in added if record["type"] == "session")
            if header["id"] != omp_id:
                raise ValueError
        saved = (record["message"] for record in added if record["type"] == "message")
        saved_user, saved_reply = saved
        if _receipt(omp_id, text, saved_user, saved_reply) != result:
            raise ValueError
        result["checkpoint"] = hashlib.sha256(after).hexdigest()
        checkpoint.touch(mode=0o600)
        checkpoint.write_text(result["checkpoint"])
        return result
