"""Native browser sign-in for enrolled workstations. Uses only the Python standard library."""

from __future__ import annotations

import base64
import hashlib
import os
import re
import secrets
import sys
import time
import webbrowser
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import TCPServer
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlencode, urlsplit


class _CallbackServer(TCPServer):
    # HTTPServer does a blocking reverse lookup even for a numeric loopback address.
    allow_reuse_address = True


def browser_code(config: dict, verifier: str) -> str:
    redirect = config["redirect_uri"]
    endpoint = urlsplit(config["authorization_endpoint"])
    if (
        not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{3,4}/callback", redirect)
        or endpoint.scheme != "https"
        or not endpoint.hostname
        or endpoint.username is not None
        or endpoint.query
        or endpoint.fragment
    ):
        raise ValueError("Invalid identity provider endpoints")
    callback = urlsplit(redirect)
    state = secrets.token_urlsafe(32)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    params = {
        "response_type": "code",
        "scope": "openid",
        "client_id": config["client_id"],
        "redirect_uri": redirect,
        "nonce": config["nonce"],
        "state": state,
        "prompt": "login",
        "max_age": "0",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    code = None

    class Callback(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, *args):
            pass

        def do_GET(self):
            nonlocal code
            target = urlsplit(self.path)
            query = parse_qs(target.query, keep_blank_values=True)
            if (
                self.headers.get("Host") != callback.netloc
                or target.path != callback.path
                or target.netloc
                or query.get("state") != [state]
                or ("iss" in query and query["iss"] != [config["issuer"]])
            ):
                self.send_error(400, "Invalid callback")
                return
            values = query.get("code", [])
            code = values[0] if len(values) == 1 and "error" not in query else ""
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(b"Return to MedinaStation in your terminal. You can close this tab.")

    with _CallbackServer(("127.0.0.1", callback.port), Callback) as server:
        server.timeout = 1
        deadline = time.monotonic() + 170
        print(f"Sign in at {endpoint.netloc} in your browser.", file=sys.stderr)
        if not webbrowser.open(config["authorization_endpoint"] + "?" + urlencode(params)):
            raise ValueError("Could not open the system browser on this workstation")
        while code is None and time.monotonic() < deadline:
            server.handle_request()
    if not code:
        raise ValueError("Browser sign-in expired or was declined")
    return code


def login(home: Path, call: Callable, take: dict | None = None) -> dict:
    config = call("login_begin", args=take or {})
    verifier = secrets.token_urlsafe(48)
    code = browser_code(config, verifier)
    response = call(
        "login_finish", args={"nonce": config["nonce"], "verifier": verifier, "code": code}
    )
    ticket = response["ticket"]
    if not re.fullmatch("[a-f0-9]{64}", ticket):
        raise ValueError("Invalid sign-in response")
    with NamedTemporaryFile(dir=home, mode="w", delete=False) as output:
        output.write(ticket)
    try:
        os.replace(output.name, home / "login.key")
    finally:
        Path(output.name).unlink(missing_ok=True)
    return {"person": response["person"], "expires": response["expires"]}
