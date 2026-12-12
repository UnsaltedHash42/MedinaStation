"""Optional native OIDC sign-in, in addition to a named workstation credential."""

import argparse
import hashlib
import json
import re
import secrets
import sqlite3
import time
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import jwt

from access import UnknownCredential, checked_handle
from station import Station, string

ATTEMPT_SECONDS = 180
TAKE_SECONDS = 90
LOGIN_SECONDS = 3600
LOGIN_REQUIRED = "Sign in on this workstation with remote.py login"
ENDPOINTS = ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri")


def settings(data: dict) -> dict:
    if not isinstance(data, dict) or set(data) != {*ENDPOINTS, "redirect_uri", "client_id"}:
        raise ValueError(
            "Expected issuer, authorization_endpoint, token_endpoint, jwks_uri, redirect_uri and client_id"
        )
    for value in data.values():
        if (
            not isinstance(value, str)
            or not value.isascii()
            or not value.isprintable()
            or " " in value
        ):
            raise ValueError("Invalid provider setting")
    if not 1 <= len(data["client_id"]) <= 256:
        raise ValueError("Invalid public client ID")
    origin = urlsplit(data["issuer"]).netloc
    for field in ENDPOINTS:
        value = urlsplit(data[field])
        if (
            value.scheme != "https"
            or not value.hostname
            or value.port == 0
            or value.netloc.endswith(":")
            or value.netloc != origin
            or value.username is not None
            or value.query
            or value.fragment
            or "\\" in data[field]
            or len(data[field]) > 2048
        ):
            raise ValueError("Use HTTPS endpoints on the issuer's origin without query strings")
    callback = urlsplit(data["redirect_uri"])
    if (
        not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{3,4}/callback", data["redirect_uri"])
        or callback.port < 1024
    ):
        raise ValueError("Use a fixed loopback redirect URI above port 1023")
    return data


def provider(s: Station) -> dict | None:
    row = s.db.execute("SELECT config FROM identity_provider WHERE id=1").fetchone()
    if row is None:
        raise PermissionError("Missing identity policy")
    return settings(json.loads(row[0])) if row[0] is not None else None


def named(s: Station, digest: str) -> sqlite3.Row:
    row = s.db.execute(
        """SELECT k.person,k.device FROM person_keys k JOIN people p ON p.handle=k.person
           WHERE k.digest=? AND p.disabled=0""",
        (digest,),
    ).fetchone()
    if not row:
        if s.db.execute("SELECT 1 FROM client_keys WHERE digest=?", (digest,)).fetchone():
            raise PermissionError("A named workstation is required")
        raise UnknownCredential("Unknown or revoked credential")
    s.principal, s.device = row
    return row


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def enforce(
    s: Station, digest: str, ticket: str, workload: bool, *, take: dict | None = None
) -> bool:
    if provider(s) is None:
        return False
    if workload:
        if not s.db.execute(
            """SELECT 1 FROM mail_tokens m JOIN login_tokens l ON l.device=m.device
               WHERE m.digest=? AND m.expires_at>CURRENT_TIMESTAMP AND l.expires>unixepoch()""",
            (digest,),
        ).fetchone():
            raise UnknownCredential("Sign in and reopen OMP")
        return True
    key = named(s, digest)
    row = s.db.execute(
        """SELECT * FROM login_tokens WHERE device=? AND digest=? AND expires>unixepoch()""",
        (key["device"], _digest(ticket)),
    ).fetchone()
    if not row:
        raise UnknownCredential(LOGIN_REQUIRED)
    if take is not None:
        if not s.db.in_transaction:
            raise RuntimeError("Takeover proof requires a transaction")
        if not s.db.execute(
            """UPDATE login_tokens SET take_id=NULL,epoch=NULL,take_until=NULL
               WHERE device=? AND take_id=? AND epoch=? AND take_until>unixepoch()""",
            (s.device, take["id"], take["epoch"]),
        ).rowcount:
            raise PermissionError("Sign in again for this takeover")
    return True


class _RejectRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _fetch(url: str, form: dict | None = None) -> dict:
    request = Request(
        url, data=urlencode(form).encode() if form else None, headers={"Accept": "application/json"}
    )
    with build_opener(ProxyHandler({}), _RejectRedirect()).open(request, timeout=6) as response:
        raw = response.read(262145)
        if response.status != 200 or len(raw) > 262144:
            raise ValueError
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise TypeError
    return result


def _claims(config: dict, args: dict, attempt: sqlite3.Row, subject: str) -> int:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", args["verifier"]):
        raise ValueError
    token = _fetch(
        config["token_endpoint"],
        {
            "grant_type": "authorization_code",
            "code": string(args["code"], "code", 4096),
            "code_verifier": args["verifier"],
            "redirect_uri": config["redirect_uri"],
            "client_id": config["client_id"],
        },
    )["id_token"]
    header = jwt.get_unverified_header(token)
    kid = header.get("kid")
    if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid:
        raise ValueError
    keys = _fetch(config["jwks_uri"])["keys"]
    (key,) = (k for k in keys if isinstance(k, dict) and k.get("kid") == kid)
    if (
        key["kty"] != "RSA"
        or key.get("use", "sig") != "sig"
        or key.get("alg", "RS256") != "RS256"
        or key.get("key_ops", ["verify"]) != ["verify"]
        or {"d", "p", "q", "dp", "dq", "qi", "oth"} & key.keys()
    ):
        raise ValueError
    public = jwt.PyJWK.from_dict(key, algorithm="RS256").key
    if public.key_size < 2048:
        raise ValueError
    claims = jwt.decode(
        token,
        public,
        algorithms=["RS256"],
        audience=config["client_id"],
        issuer=config["issuer"],
        options={
            "strict_aud": True,
            "require": ["iss", "sub", "aud", "nonce", "iat", "exp", "auth_time"],
        },
    )
    now = int(time.time())
    if (
        claims["sub"] != subject
        or claims["nonce"] != attempt["nonce"]
        or claims.get("azp", config["client_id"]) != config["client_id"]
        or any(type(claims[k]) is not int for k in ("iat", "auth_time", "exp"))
        or not attempt["started"] - 5 <= claims["auth_time"] <= claims["iat"] <= now
    ):
        raise ValueError
    return min(claims["exp"], now + LOGIN_SECONDS)


def _linked(s: Station, digest: str) -> tuple[dict, str]:
    named(s, digest)
    config = provider(s)
    if not config:
        raise PermissionError("The host has not enabled browser sign-in")
    link = s.db.execute(
        "SELECT subject FROM identity_links WHERE person=? AND issuer=? AND suspended=0",
        (s.principal, config["issuer"]),
    ).fetchone()
    if not link:
        raise PermissionError("The host must link this account to the identity provider")
    return config, link["subject"]


def login(s: Station, digest: str, op: str, args: dict) -> dict:
    with s.transaction():
        config, subject = _linked(s, digest)
        if op == "logout":
            _end(s, s.device)
            s.record("logout")
            return {"signed_out": True}
        if op == "login_begin":
            nonce = secrets.token_urlsafe(32)
            sid = string(args["id"], "session ID", 36) if "id" in args else None
            epoch = string(args["epoch"], "epoch", 20) if sid else None
            s.db.execute(
                "INSERT OR REPLACE INTO login_attempts VALUES(?,?,unixepoch(),?,?)",
                (s.device, nonce, sid, epoch),
            )
            return {
                k: config[k]
                for k in ("issuer", "client_id", "redirect_uri", "authorization_endpoint")
            } | {"nonce": nonce}
        attempt = s.db.execute(
            """SELECT * FROM login_attempts WHERE device=? AND nonce=?
               AND started>unixepoch()-?""",
            (s.device, args["nonce"], ATTEMPT_SECONDS),
        ).fetchone()
        if not attempt:
            raise UnknownCredential("Sign-in expired or already used")

    # Never hold the registry write lock across a token exchange.
    try:
        expires = _claims(config, args, attempt, subject)
    except (
        jwt.PyJWTError,
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
        HTTPException,
        OSError,
    ):
        with s.transaction():
            s.db.execute(
                "DELETE FROM login_attempts WHERE device=? AND nonce=?",
                (s.device, attempt["nonce"]),
            )
            s.record("login_failed")
        raise UnknownCredential("Could not verify sign-in. Start a new login.") from None
    with s.transaction():
        if (
            _linked(s, digest) != (config, subject)
            or not s.db.execute(
                """DELETE FROM login_attempts WHERE device=? AND nonce=?
               AND started>unixepoch()-? AND unixepoch()<?""",
                (s.device, attempt["nonce"], ATTEMPT_SECONDS, expires),
            ).rowcount
        ):
            raise UnknownCredential("Sign-in expired or revoked")
        # Agent tokens belong to the previous login, even when this login is a takeover.
        s.db.execute("DELETE FROM mail_tokens WHERE device=?", (s.device,))
        ticket = secrets.token_hex(32)
        s.db.execute(
            "INSERT OR REPLACE INTO login_tokens VALUES(?,?,?,?,?,unixepoch()+?)",
            (
                s.device,
                _digest(ticket),
                expires,
                attempt["take_id"],
                attempt["epoch"],
                TAKE_SECONDS,
            ),
        )
        s.record("login")
        return {"ticket": ticket, "expires": expires, "person": s.principal}


def _end(s: Station, device: str) -> None:
    for table in ("login_attempts", "login_tokens", "mail_tokens"):
        s.db.execute(f"DELETE FROM {table} WHERE device=?", (device,))


def add_commands(sub: argparse._SubParsersAction) -> None:
    actions = sub.add_parser("identity", help="manage required OIDC sign-in").add_subparsers(
        dest="action", required=True
    )
    actions.add_parser("configure", help="require sign-in for this registry").add_argument(
        "file", type=Path
    )
    actions.add_parser("status", help="show policy and enrolled workstations")
    link = actions.add_parser("link", help="bind one account to a stable issuer subject")
    link.add_argument("person")
    link.add_argument("subject")
    actions.add_parser("suspend", help="block the person's sign-ins and end access").add_argument(
        "person"
    )
    actions.add_parser("resume", help="allow the linked person to sign in again").add_argument(
        "person"
    )
    actions.add_parser(
        "signout", help="end logins for all of a person's workstations"
    ).add_argument("person")
    actions.add_parser("revoke-device", help="remove a workstation by UUID").add_argument("device")


def run_command(s: Station, args: argparse.Namespace) -> None:
    with s.transaction():
        if args.action == "revoke-device":
            key = s.db.execute(
                "DELETE FROM person_keys WHERE device=? RETURNING person,device", (args.device,)
            ).fetchone()
            if not key:
                raise ValueError("Unknown device")
            s.device = key["device"]
            s.record("revoke_key", subject=key["person"])
            return
        config = provider(s)
        if args.action == "status":
            rows = s.db.execute(
                """SELECT p.handle AS person,p.disabled,k.device,i.person IS NOT NULL AS linked,
                   i.suspended,datetime(l.expires,'unixepoch') AS login_expires,
                   (SELECT COUNT(*) FROM mail_tokens m WHERE m.device=k.device AND m.expires_at>CURRENT_TIMESTAMP)
                   AS active_mail_tokens FROM people p LEFT JOIN person_keys k ON k.person=p.handle
                   LEFT JOIN identity_links i ON p.handle=i.person
                   LEFT JOIN login_tokens l ON l.device=k.device AND l.expires>unixepoch()
                   ORDER BY p.handle,k.device"""
            )
            print(
                json.dumps(
                    {
                        "issuer": config["issuer"] if config else None,
                        "accounts": list(map(dict, rows)),
                    }
                )
            )
            return
        if args.action == "configure":
            new = settings(json.loads(args.file.read_text()))
            if config and any(config[k] != new[k] for k in ("issuer", "client_id")):
                raise ValueError("Changing the issuer or client requires a new registry")
            if new == config:
                return
            s.db.execute("UPDATE identity_provider SET config=? WHERE id=1", (json.dumps(new),))
            for table in ("login_tokens", "login_attempts", "mail_tokens"):
                s.db.execute(f"DELETE FROM {table}")
            s.record("identity_configure")
            return
        if not config:
            raise ValueError("Configure the provider before linking accounts")
        person = checked_handle(args.person)
        if not s.db.execute(
            "SELECT 1 FROM people WHERE handle=? AND disabled=0", (person,)
        ).fetchone():
            raise ValueError("Choose an active account")
        if args.action == "link":
            subject = string(args.subject, "subject", 255)
            if not subject.isascii() or not subject.isprintable() or subject != args.subject:
                raise ValueError("Use the exact OIDC subject")
            if not s.db.execute(
                "INSERT OR IGNORE INTO identity_links(person,issuer,subject) VALUES(?,?,?)",
                (person, config["issuer"], subject),
            ).rowcount:
                raise ValueError("Person or subject already linked")
        else:
            if (
                args.action in ("suspend", "resume")
                and not s.db.execute(
                    "UPDATE identity_links SET suspended=? WHERE person=?",
                    (args.action == "suspend", person),
                ).rowcount
            ):
                raise ValueError("Person has no linked identity")
            if args.action != "resume":
                for key in s.db.execute("SELECT device FROM person_keys WHERE person=?", (person,)):
                    _end(s, key[0])
        s.record("identity_" + args.action, subject=person)
