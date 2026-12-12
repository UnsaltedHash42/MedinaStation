"""Serve a MedinaStation mailbox or manage local accounts on its host."""

import argparse
import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
from contextlib import asynccontextmanager, closing
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute

import budgets
import consultations
import desk
import enrollment
import identity
import knowledge
import ledger
import notifications
import receivers
from access import (
    UnknownCredential,
    authenticate,
    authorized,
    delegation,
    disable,
    handoff,
    issue_mail_token,
    provision,
    revoke,
)
from medina_cli import tool
from shared_sessions import OPERATIONS, Runner, SessionConflict, SharedSessions
from station import Station, string


def grant(root: Path, address: str, digest: str) -> None:
    provision(root, digest, address=address)


def dispatch(
    root: Path, token: str, data: dict, shared: SharedSessions | None = None, ticket: str = ""
) -> tuple[int, object]:
    if token.startswith("invite_") and data.get("op") == "enroll_device":
        s = Station(root, initialize=False)
        with closing(s.db):
            return 200, enrollment.redeem(s, token, data.get("args"))
    workload = token.startswith(("mail_", "kb_"))
    if not re.fullmatch("(?:(?:mail|kb)_)?[a-f0-9]{64}", token):
        return 401, {"error": "Authentication required"}
    digest = hashlib.sha256(token.encode()).hexdigest()
    s = Station(root, initialize=False)
    with closing(s.db):
        op = data.get("op")
        if not isinstance(op, str):
            raise TypeError("Expected an operation name")
        address = data.get("address")
        if address is not None:
            address = string(address, "address", 98)
        if token.startswith("kb_") and op not in consultations.AGENT_TOOLS:
            raise PermissionError("This credential only permits published knowledge and proposals")
        if token.startswith("mail_") and op not in (
            "mail_status",
            "replies",
            "directory",
            "thread",
            "inbox",
            "request",
            "accept",
            "reply",
        ):
            raise PermissionError("OMP credentials allow mail operations only")
        args = data.get("args", {})
        if not isinstance(args, dict) or any(not isinstance(value, str) for value in args.values()):
            raise TypeError("Expected a tool argument object with string values")
        if op in ("login_begin", "login_finish", "logout"):
            return 200, identity.login(s, digest, op, args)
        if op == "desk":
            if address is not None:
                raise ValueError("Desk covers all authorized agents. Omit --as.")
            with s.transaction():
                identity.enforce(s, digest, ticket, workload)
                key = identity.named(s, digest)
                return 200, desk.overview(s, key["person"], key["device"], args)
        if shared and op in OPERATIONS:

            def check_session() -> None:
                identity.enforce(
                    s, digest, ticket, workload, take=args if op == "session_take" else None
                )

            s.check_access = check_session
            return 200, shared.call(s, digest, op, address, args)
        # Resolve the login, device and mailbox from one registry snapshot.
        with s.db:
            s.db.execute("BEGIN")
            identity.enforce(s, digest, ticket, workload)
            if (
                op == "directory"
                and not workload
                and address is None
                and s.db.execute("SELECT 1 FROM person_keys WHERE digest=?", (digest,)).fetchone()
            ):
                identity.named(s, digest)
                return 200, receivers.directory(s, args, named=True)
            if op == "mine":
                key = s.db.execute(
                    "SELECT person FROM person_keys WHERE digest=?", (digest,)
                ).fetchone()
                if key:
                    return 200, authorized(s, key["person"])
            actor, device = authenticate(s, digest, address, workload=workload)
            if op in ("mail_status", "replies"):
                if not device:
                    raise PermissionError("A named workstation is required")
                if op == "replies":
                    offset = args.get("offset", "0")
                    if set(args) - {"offset"} or not re.fullmatch(r"[0-9]{1,10}", offset):
                        raise ValueError("Expected a nonnegative reply offset")
                    return 200, notifications.replies(s, actor["id"], int(offset))
                if args:
                    raise ValueError("Unexpected mail status option")
                return 200, notifications.mail_status(s, actor["id"])
        s.principal = actor["principal"]
        s.device = device
        address = actor["address"]

        def check_access() -> None:
            identity.enforce(s, digest, ticket, workload)
            current, active_device = authenticate(s, digest, address, workload=workload)
            if current != actor or active_device != device:
                raise PermissionError("Access changed during the request")

        s.check_access = check_access
        s.accepts_mail = lambda agent: receivers.accepts_mail(s, agent)

        def mail_result(result):
            # A long Relay read must not outlive the caller's device or delegation.
            with s.db:
                s.db.execute("BEGIN")
                check_access()
            for row in result if isinstance(result, list) else [result]:
                row.pop("sender_session", None)
                row.pop("reviewer_session", None)
            return result

        if op == "open_knowledge":
            return 200, issue_mail_token(s, actor, device, knowledge=True)
        if op in knowledge.OPERATIONS or op in consultations.OPERATIONS:
            if actor["access"] != "owner" or not device:
                raise PermissionError("Select an agent you own")
            return 200, consultations.call(s, actor, op, args, shared, workload=workload)
        if op == "mine":
            return 200, [actor]
        if op == "whoami":
            return 200, actor
        if op == "open_omp":
            return 200, issue_mail_token(s, actor, device)
        if op == "board":
            return 200, {"actor": actor, "requests": mail_result(s.reviews(address))}
        if op in ("delegate", "undelegate", "delegates"):
            return 200, delegation(s, actor, op, args)
        if op not in ("directory", "inbox", "thread", "request", "accept", "reply", "handoff"):
            return 400, {"error": "Unknown operation"}
        # Preserve pre-MVP session IDs for existing single-agent clients.
        prefix = actor["id"] + "/"
        if device:
            prefix += device + "/"
        if workload:
            prefix += "omp/"
        raw_session = string(data.get("session"), "session", 160 - len(prefix))
        if "/" in raw_session or not raw_session.isprintable():
            raise ValueError("Invalid client session label")
        session = prefix + raw_session
        if op == "directory":
            s.bind(actor["id"], session)
            with s.transaction():
                return 200, receivers.directory(
                    s, args, named=not workload and actor["access"] == "owner"
                )
        if op == "handoff":
            return 200, mail_result(handoff(s, actor, session, args))
        return 200, mail_result(tool(s, address, session, op, args))


def app(
    root: Path,
    runner: Runner | None = None,
    *,
    require_oidc: bool = False,
    audit_anchor: Path | None = None,
    knowledge_funding: str | None = None,
) -> Starlette:
    station = Station(root, initialize=False)
    with closing(station.db):
        tables = {
            row["name"]
            for row in station.db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        missing = {"agents", "sessions", "requests", "client_keys"} - tables
        if missing:
            raise RuntimeError(
                "Incomplete hosted registry; missing tables: " + ", ".join(sorted(missing))
            )

        station.upgrade()
        with station.db:
            station.db.execute("BEGIN")
            if require_oidc and not identity.provider(station):
                raise RuntimeError(
                    "This host requires OIDC. Configure the registry before serving it."
                )
            if audit_anchor is not None:
                ledger.verify(station.db, ledger.load_checkpoint(audit_anchor))

    shared = SharedSessions(root, runner, knowledge_funding=knowledge_funding)
    notices = notifications.Notifications(root)

    @asynccontextmanager
    async def lifespan(_app):
        with shared.serving():
            yield

    async def call(request: Request) -> JSONResponse:
        auth = request.headers.get("authorization", "")
        if not auth.startswith("Bearer "):
            return JSONResponse({"error": "Authentication required"}, status_code=401)
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > 32768:
                return JSONResponse({"error": "Request too large"}, status_code=413)
            body.extend(part)
        try:
            data = json.loads(body)
            if not isinstance(data, dict):
                raise TypeError("Expected a JSON object")
            ticket = request.headers.get("x-medina-login", "")
            code, result = await run_in_threadpool(dispatch, root, auth[7:], data, shared, ticket)
            if code == 200:
                notices.changed(data["op"], result)
        except SessionConflict as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)
        except budgets.BudgetExceeded as exc:
            return JSONResponse({"error": str(exc)}, status_code=429)
        except UnknownCredential as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        except PermissionError as exc:
            return JSONResponse({"error": str(exc)}, status_code=403)
        except sqlite3.OperationalError as exc:
            logging.getLogger(__name__).error(
                "Mailbox storage unavailable (%s)", getattr(exc, "sqlite_errorname", "SQLITE_ERROR")
            )
            return JSONResponse({"error": "Mailbox storage unavailable"}, status_code=503)
        except KeyError:
            return JSONResponse({"error": "Missing required field"}, status_code=400)
        except (ValueError, TypeError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse(result, status_code=code, headers={"Cache-Control": "no-store"})

    return Starlette(
        routes=[
            Route("/v1/call", call, methods=["POST"]),
            WebSocketRoute("/v1/notify", notices.subscribe),
        ],
        lifespan=lifespan,
    )


def add_omp_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--omp-home", type=Path, help="private host directory for shared conversations"
    )
    parser.add_argument("--omp-model", help="explicit OMP provider/model for shared conversations")
    parser.add_argument(
        "--knowledge-funding",
        choices=consultations.FUNDING,
        help="opt in to owner-approved knowledge turns with the host OMP profile",
    )


def shared_runner(args: argparse.Namespace) -> Runner | None:
    if args.omp_home is None and args.omp_model is None:
        if args.knowledge_funding:
            raise ValueError("Knowledge turns require --omp-home and --omp-model")
        return None
    if not args.omp_home or not args.omp_model:
        raise ValueError("Supply both --omp-home and --omp-model to enable shared conversations")
    from shared_omp import SharedOMP

    return SharedOMP(args.omp_home, args.omp_model)


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    sub = parser.add_subparsers(dest="cmd", required=True)
    single = sub.add_parser("grant", help="enroll a legacy single-agent credential")
    single.add_argument("address")
    single.add_argument("digest")
    person = sub.add_parser("enroll", help="bind a workstation digest to a named owner")
    person.add_argument("person")
    person.add_argument("digest")
    sub.add_parser("revoke", help="remove one credential").add_argument("digest")
    sub.add_parser("disable", help="offboard an account and remove all its access").add_argument(
        "person"
    )
    sub.add_parser("audit", help="print action metadata in sequence order")
    sub.add_parser("usage", help="summarize hosted OMP usage by sponsor and model")
    budgets.add_commands(sub)
    enrollment.add_commands(sub)
    identity.add_commands(sub)
    ledger.add_commands(sub)
    srv = sub.add_parser("serve")
    srv.add_argument("--bind", required=True)
    srv.add_argument("--port", type=int, default=8476)
    srv.add_argument("--cert", required=True)
    srv.add_argument("--key", required=True)
    srv.add_argument("--require-oidc", action="store_true", help="refuse a key-only registry")
    srv.add_argument(
        "--audit-anchor",
        type=Path,
        help="verify history against a trusted checkpoint before serving",
    )
    add_omp_options(srv)
    args = parser.parse_args()
    if args.cmd == "grant":
        grant(args.state, args.address, args.digest)
    elif args.cmd == "enroll":
        provision(args.state, args.digest, person=args.person)
    elif args.cmd != "serve":
        station = Station(args.state, initialize=False)
        with closing(station.db):
            station.upgrade()
            if args.cmd == "budget":
                budgets.run_command(station, args)
            elif args.cmd == "invite":
                enrollment.run_command(station, args)
            elif args.cmd == "identity":
                identity.run_command(station, args)
            elif args.cmd.startswith("audit-"):
                ledger.run_command(station, args)
            elif args.cmd == "disable":
                disable(station, args.person)
            elif args.cmd == "revoke":
                revoke(station, args.digest)
            elif args.cmd == "usage":
                from usage import shared_usage

                for totals in shared_usage(station):
                    print(json.dumps(totals))
            else:
                for row in station.db.execute("SELECT * FROM events ORDER BY seq"):
                    print(json.dumps(dict(row)))
    else:
        uvicorn.run(
            app(
                args.state,
                shared_runner(args),
                require_oidc=args.require_oidc,
                audit_anchor=args.audit_anchor,
                knowledge_funding=args.knowledge_funding,
            ),
            host=args.bind,
            port=args.port,
            ssl_certfile=args.cert,
            ssl_keyfile=args.key,
            ws_max_size=1024,
            ws_max_queue=1,
            ws_per_message_deflate=False,
            access_log=False,
            proxy_headers=False,
            limit_concurrency=32,
        )


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, sqlite3.Error, OSError) as error:
        sys.exit(str(error))
