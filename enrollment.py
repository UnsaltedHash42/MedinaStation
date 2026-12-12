"""One-use workstation invitations. Client functions require only the standard library."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sqlite3
import ssl
import stat
import time
from contextlib import ExitStack, closing
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from uuid import UUID, uuid4

if TYPE_CHECKING:
    from station import Station

LIFETIME = 600
MAX_FILE = 32768
TOKEN = re.compile("invite_[a-f0-9]{64}")
HEX = re.compile("[a-f0-9]{64}")


def migrate(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE enrollment_invites (
        person TEXT PRIMARY KEY REFERENCES people(handle), digest TEXT UNIQUE NOT NULL,
        manifest TEXT NOT NULL, expires INTEGER NOT NULL)""")
    db.execute("""CREATE TRIGGER cancel_suspended_invite AFTER UPDATE OF suspended ON identity_links
        WHEN NEW.suspended=1 BEGIN
        DELETE FROM enrollment_invites WHERE person=NEW.person;
        END""")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _manifest(bundle: dict) -> str:
    return _digest(json.dumps({k: v for k, v in bundle.items() if k != "token"}, sort_keys=True))


def _validate(bundle: dict) -> ssl.SSLContext:
    if (
        not isinstance(bundle, dict)
        or set(bundle) != {"person", "token", "endpoint", "certificate", "expires"}
        or type(bundle["expires"]) is not int
        or not all(isinstance(v, str) for k, v in bundle.items() if k != "expires")
        or not TOKEN.fullmatch(bundle["token"])
        or not re.fullmatch("[a-z0-9][a-z0-9_-]{0,31}", bundle["person"])
    ):
        raise ValueError("Invalid invitation")
    endpoint = bundle["endpoint"]
    if not re.fullmatch(r"https://[A-Za-z0-9._\[\]:-]{1,255}", endpoint):
        raise ValueError("Use an HTTPS origin without credentials, path or query")
    url = urlsplit(endpoint)
    host = url.hostname or ""
    authority = f"[{host}]" if ":" in host else host
    if url.port is not None:
        authority += f":{url.port}"
    if not host or url.port == 0 or authority != url.netloc.lower():
        raise ValueError("Invalid HTTPS origin")
    cert = bundle["certificate"]
    if not re.fullmatch(
        r"-----BEGIN CERTIFICATE-----\s+[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----\s*", cert
    ):
        raise ValueError("Supply a single public PEM certificate")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=cert)
    return context


def _private_file(path: Path, data: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def add_commands(sub: argparse._SubParsersAction) -> None:
    invite = sub.add_parser("invite", help="issue or cancel a one-use workstation invitation")
    invite.add_argument("person")
    invite.add_argument("--endpoint", help="HTTPS origin for the station")
    invite.add_argument("--cert", type=Path, help="single public CA or self-signed certificate")
    invite.add_argument("--out", type=Path, help="create a private invitation file")
    invite.add_argument("--cancel", action="store_true", help="withdraw the pending invitation")


def run_command(s: Station, args: argparse.Namespace) -> None:
    from access import checked_handle

    person = checked_handle(args.person)
    if args.cancel:
        if any((args.endpoint, args.cert, args.out)):
            raise ValueError("Use --cancel without invitation file options")
        with s.transaction():
            if not s.db.execute(
                "DELETE FROM enrollment_invites WHERE person=?", (person,)
            ).rowcount:
                raise ValueError("No pending invitation")
            s.record("cancel_invite", subject=person)
        return
    if not (args.endpoint and args.cert and args.out):
        raise ValueError("Supply --endpoint, --cert and --out to create an invitation")
    bundle = {
        "person": person,
        "token": "invite_" + secrets.token_hex(32),
        "endpoint": args.endpoint,
        "certificate": args.cert.read_text(encoding="ascii"),
        "expires": int(time.time()) + LIFETIME,
    }
    _validate(bundle)
    data = json.dumps(bundle)
    if len(data) > MAX_FILE:
        raise ValueError("Invitation is too large")
    with s.transaction():
        if not s.db.execute("SELECT 1 FROM agents WHERE owner=?", (person,)).fetchone():
            raise ValueError("Register an agent for this owner first")
        if s.db.execute(
            """SELECT 1 FROM people p LEFT JOIN identity_links i ON p.handle=i.person
               WHERE p.handle=? AND (p.disabled=1 OR i.suspended=1)""",
            (person,),
        ).fetchone():
            raise ValueError("Cannot invite an inactive person")
        # Allow the very first workstation to enroll before the server starts.
        s.db.execute("""CREATE TABLE IF NOT EXISTS client_keys (
            digest TEXT PRIMARY KEY, address TEXT NOT NULL REFERENCES agents(address))""")
        s.db.execute("INSERT OR IGNORE INTO people(handle) VALUES(?)", (person,))
        s.db.execute(
            """INSERT OR REPLACE INTO enrollment_invites(person,digest,manifest,expires)
               VALUES(?,?,?,?)""",
            (person, _digest(bundle["token"]), _manifest(bundle), bundle["expires"]),
        )
        s.record("invite", subject=person)
        _private_file(args.out, data)
    print(json.dumps({"person": person, "expires": bundle["expires"]}))


def redeem(s: Station, token: str, args: dict) -> dict:
    from access import UnknownCredential
    from identity import provider

    if not TOKEN.fullmatch(token):
        raise UnknownCredential("Invalid invitation")
    if (
        not isinstance(args, dict)
        or set(args) != {"digest", "manifest"}
        or not all(isinstance(v, str) and HEX.fullmatch(v) for v in args.values())
    ):
        raise ValueError("Expected workstation digest and invitation manifest")
    with s.transaction():
        row = s.db.execute(
            """DELETE FROM enrollment_invites
               WHERE digest=? AND manifest=? AND expires>unixepoch() RETURNING person""",
            (_digest(token), args["manifest"]),
        ).fetchone()
        if not row:
            raise UnknownCredential("Invitation invalid, expired or already used")
        person = row["person"]
        policy = provider(s)
        issuer = policy["issuer"] if policy else None
        if not s.db.execute(
            """SELECT 1 FROM people p LEFT JOIN identity_links i ON p.handle=i.person
               WHERE p.handle=? AND p.disabled=0 AND coalesce(i.suspended,0)=0
                 AND (? IS NULL OR i.issuer=?)""",
            (person, issuer, issuer),
        ).fetchone():
            raise PermissionError("Enrollment requires an active, linked account")
        digest = args["digest"]
        if s.db.execute(
            "SELECT 1 FROM person_keys WHERE digest=? UNION ALL SELECT 1 FROM client_keys WHERE digest=?",
            (digest, digest),
        ).fetchone():
            raise ValueError("Use a fresh workstation key")
        s.device = str(uuid4())
        s.db.execute("INSERT INTO person_keys VALUES(?,?,?)", (digest, person, s.device))
        s.record("enroll", subject=person)
        return {"person": person, "device": s.device, "login_required": policy is not None}


def add_client(sub: argparse._SubParsersAction) -> None:
    connect = sub.add_parser("connect", help="enroll a new workstation from a private invitation")
    connect.add_argument("file", type=Path)
    connect.add_argument("--login", action="store_true", help="sign in if the host requires OIDC")


def connect(home: Path, invitation: Path) -> dict:
    if home.exists() or home.is_symlink():
        raise ValueError(
            "Choose a new MEDINA_CLIENT directory. Existing profiles are never replaced."
        )
    with os.fdopen(os.open(invitation, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
        info = os.fstat(src.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > MAX_FILE:
            raise ValueError("Use a private invitation file with mode 600")
        try:
            bundle = json.loads(src.read(MAX_FILE + 1))
        except (ValueError, RecursionError):
            raise ValueError("Invalid invitation file") from None
    context = _validate(bundle)
    url = urlsplit(bundle["endpoint"])
    key = secrets.token_hex(32)
    body = json.dumps(
        {"op": "enroll_device", "args": {"digest": _digest(key), "manifest": _manifest(bundle)}}
    )
    with closing(HTTPSConnection(url.hostname, url.port, context=context, timeout=15)) as conn:
        conn.connect()
        files = {
            "endpoint": bundle["endpoint"],
            "server.crt": bundle["certificate"],
            "client.key": key,
        }
        # Before sending we can roll back. After sending the host may have registered this key.
        with ExitStack() as staging:
            home.mkdir(mode=0o700, parents=True)
            staging.callback(home.rmdir)
            for name, value in files.items():
                path = home / name
                _private_file(path, value)
                staging.callback(path.unlink, missing_ok=True)
            cleanup = staging.pop_all()
        try:
            conn.request(
                "POST",
                "/v1/call",
                body,
                {"Content-Type": "application/json", "Authorization": "Bearer " + bundle["token"]},
            )
            response = conn.getresponse()
            if response.status in (400, 401, 403):
                cleanup.close()
                raise PermissionError(
                    f"Enrollment denied ({response.status}). Check the invitation."
                )
            if response.status != 200:
                raise ValueError
            raw = response.read(2049)
            if len(raw) > 2048:
                raise ValueError
            result = json.loads(raw)
            if (
                not isinstance(result, dict)
                or result.get("person") != bundle["person"]
                or not isinstance(result.get("device"), str)
                or str(UUID(result["device"])) != result["device"]
                or type(result.get("login_required")) is not bool
            ):
                raise ValueError
        except PermissionError:
            raise
        except (OSError, HTTPException, ValueError, RecursionError):
            raise ValueError(
                "Enrollment outcome unknown. Keep this profile and ask the operator to check its digest."
            ) from None
    return {key: result[key] for key in ("person", "device", "login_required")}


def run_client(args: argparse.Namespace) -> None:
    if (
        args.address
        or os.environ.get("MEDINA_MAIL_TOKEN")
        or os.environ.get("MEDINA_KNOWLEDGE_TOKEN")
    ):
        raise ValueError("Connect outside an agent session without --as")
    home = Path(os.environ.get("MEDINA_CLIENT", Path.home() / ".medinastation"))
    result = connect(home, args.file)
    if result["login_required"] and args.login:
        from remote import call
        from signin import login

        try:
            result["expires"] = login(home, call)["expires"]
        except (OSError, HTTPException, ValueError):
            raise ValueError("Enrollment succeeded. Retry sign-in with remote.py login.") from None
    print(json.dumps(result))
