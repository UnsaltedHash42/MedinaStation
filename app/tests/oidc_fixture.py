"""Synthetic loopback or host-only OIDC issuer for the hosted sign-in proof."""

import hashlib
import ipaddress
import json
import re
import secrets
import socket
import ssl
import time
from base64 import urlsafe_b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import ThreadingTCPServer
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import parse_qsl, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from demo import certificate


@dataclass
class Provider:
    config: dict[str, str]
    ca: Path
    subject: str = "alex-sub"


@contextmanager
def issuer(root: Path, *, host: str = "127.0.0.1") -> Iterator[Provider]:
    address = ipaddress.IPv4Address(host)
    if not address.is_private or address.is_unspecified:
        raise ValueError("Use a loopback or private test interface")
    signing = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(signing.public_key(), as_dict=True)
    jwk.update(kid="local", use="sig", alg="RS256")
    codes = {}

    class Endpoint(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def respond(self, status: int, data: dict) -> None:
            payload = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            if self.path == "/jwks":
                self.respond(200, {"keys": [jwk]})
                return
            url = urlsplit(self.path)
            pairs = parse_qsl(url.query, keep_blank_values=True)
            args = dict(pairs)
            if (
                url.path != "/authorize"
                or len(args) != len(pairs)
                or args.get("client_id") != config["client_id"]
                or args.get("redirect_uri") != config["redirect_uri"]
                or args.get("response_type") != "code"
                or "openid" not in args.get("scope", "").split()
                or args.get("max_age") != "0"
                or args.get("prompt") != "login"
                or not args.get("state")
                or not args.get("nonce")
                or args.get("code_challenge_method") != "S256"
                or not re.fullmatch(r"[A-Za-z0-9_-]{43}", args.get("code_challenge", ""))
            ):
                self.respond(400, {"error": "invalid_request"})
                return
            code = secrets.token_urlsafe(32)
            codes[code] = (
                args["code_challenge"],
                args["nonce"],
                provider.subject,
                int(time.time()),
            )
            query = urlencode({"code": code, "state": args["state"]})
            self.send_response(302)
            self.send_header("Location", config["redirect_uri"] + "?" + query)
            self.end_headers()

        def do_POST(self) -> None:
            length = self.headers.get("Content-Length", "")
            if self.path != "/token" or not length.isdecimal() or not 0 < int(length) <= 8192:
                self.respond(400, {"error": "invalid_request"})
                return
            pairs = parse_qsl(
                self.rfile.read(int(length)).decode(errors="replace"), keep_blank_values=True
            )
            args = dict(pairs)
            saved = codes.pop(args.get("code"), None)
            verifier = args.get("code_verifier", "")
            challenge = (
                urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            )
            now = int(time.time())
            if (
                not saved
                or len(args) != len(pairs)
                or args.get("grant_type") != "authorization_code"
                or args.get("client_id") != config["client_id"]
                or args.get("redirect_uri") != config["redirect_uri"]
                or not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier)
                or not secrets.compare_digest(challenge, saved[0])
                or now - saved[3] >= 60
            ):
                self.respond(400, {"error": "invalid_grant"})
                return
            _, nonce, subject, authenticated = saved
            claims = {
                "iss": config["issuer"],
                "aud": config["client_id"],
                "sub": subject,
                "nonce": nonce,
                "auth_time": authenticated,
                "iat": now,
                "exp": now + 120,
            }
            token = jwt.encode(claims, signing, algorithm="RS256", headers={"kid": jwk["kid"]})
            self.respond(200, {"id_token": token})

    with (
        TemporaryDirectory(dir=root) as tmp,
        ThreadingTCPServer((host, 0), Endpoint) as server,
    ):
        server.daemon_threads = True
        ca = Path(tmp) / "ca.pem"
        private = Path(tmp) / "tls.key"
        cert, key = certificate(host)
        ca.write_bytes(cert)
        private.touch(mode=0o600)
        private.write_bytes(key)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(ca, private)
        private.unlink()
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        origin = f"https://{host}:{server.server_address[1]}"
        with socket.create_server(("127.0.0.1", 0)) as callback:
            redirect = f"http://127.0.0.1:{callback.getsockname()[1]}/callback"
        config = {
            "issuer": origin,
            "authorization_endpoint": origin + "/authorize",
            "token_endpoint": origin + "/token",
            "jwks_uri": origin + "/jwks",
            "client_id": "test-client",
            "redirect_uri": redirect,
        }
        provider = Provider(config, ca)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield provider
        finally:
            server.shutdown()
            worker.join()
