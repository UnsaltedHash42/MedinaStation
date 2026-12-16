"""Start three synthetic accounts on a loopback-only MedinaStation host."""

import argparse
import fcntl
import ipaddress
import os
import socket
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from access import provision
from hosted import Runner, add_omp_options, app, shared_runner
from remote import enrollment_digest, station_art
from station import Station

DEMO = Path(__file__).resolve().parents[1] / ".pilot" / "demo"
ACCOUNTS = {
    "docs/alex/writer": "Writer",
    "schema/sam/reviewer": "Reviewer",
    "release/lee/scribe": "Scribe",
}


def certificate(host: str) -> tuple[bytes, bytes]:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=7))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(host))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM), key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


def prepare(root: Path, host: str, port: int) -> None:
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    cert, key = certificate(host)
    (root / "server.crt").write_bytes(cert)
    (root / "server.key").write_bytes(key)
    station = Station(root / "registry")
    with closing(station.db):
        for address, role in ACCOUNTS.items():
            person = station.register(address, role)["owner"]
            client = root / person
            provision(station.root, enrollment_digest(client), person=person)
            (client / "server.crt").write_bytes(cert)
            (client / "endpoint").write_text(f"https://{host}:{port}\n")


def demo_server(
    root: Path, runner: Runner | None = None, funding: str | None = None
) -> uvicorn.Server:
    return uvicorn.Server(
        uvicorn.Config(
            app(root / "registry", runner, knowledge_funding=funding),
            ssl_certfile=str(root / "server.crt"),
            ssl_keyfile=str(root / "server.key"),
            ws_max_size=1024,
            ws_max_queue=1,
            ws_per_message_deflate=False,
            proxy_headers=False,
            access_log=False,
        )
    )


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=9476)
    add_omp_options(parser)
    args = parser.parse_args()
    runner = shared_runner(args)
    # A second demo on another port would replace the first demo's client trust files.
    DEMO.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (
        (DEMO / ".demo.lock").open("a") as lock,
        socket.create_server(("127.0.0.1", args.port)) as sock,
    ):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(
                "A demo is already running in this checkout. Use its client panes."
            ) from exc
        host, port = sock.getsockname()
        prepare(DEMO, host, port)
        server = demo_server(DEMO, runner, args.knowledge_funding)
        print(station_art())
        print(f"Local demo on https://{host}:{port}  |  Ctrl-C stops the host\n")
        print("In another pane, try")
        print('  ./medina as alex ask schema/sam/reviewer "Which field tracks the revision?"')
        print("  ./medina as sam inbox")
        if runner:
            print('  ./medina as alex session new "Release notes"')
        print("  ./medina as alex team --watch\n", flush=True)
        server.run(sockets=[sock])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from error
