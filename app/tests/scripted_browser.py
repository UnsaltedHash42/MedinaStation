"""Exercise the stdlib workstation CLI with a synthetic browser on the same device."""

import io
import os
import re
import ssl
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, build_opener


def main() -> None:
    # On the disposable guest this helper and the client live side by side.
    here = Path(__file__).resolve().parent
    if here.name == "tests":
        sys.path.insert(0, str(here.parent))
    import remote

    authorize, callback, *args = sys.argv[1:]
    if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/callback", callback):
        raise ValueError("Expected a workstation loopback callback")

    class CallbackOnly(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not req.full_url.startswith(authorize + "?") or not newurl.startswith(
                callback + "?"
            ):
                raise ValueError("Unexpected authorization redirect")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = build_opener(
        ProxyHandler({}),
        CallbackOnly(),
        HTTPSHandler(context=ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])),
    )
    visits = []

    def visit(url):
        with opener.open(url, timeout=6) as response:
            return response.status == 200 and response.url.startswith(callback + "?")

    def launch(url):
        if not url.startswith(authorize + "?"):
            raise ValueError("Unexpected authorization endpoint")
        visits.append(pool.submit(visit, url))
        return True

    ticket = Path(os.environ["MEDINA_CLIENT"]) / "login.key"
    existed = ticket.exists()
    output = io.StringIO()
    sys.argv = ["remote.py", "--json", *args]
    error = None
    pool = ThreadPoolExecutor(max_workers=1)
    with pool, patch("webbrowser.open", side_effect=launch), redirect_stdout(output):
        try:
            with patch("socket.getfqdn", side_effect=AssertionError("Unexpected reverse lookup")):
                remote.main()
        except ValueError as exc:
            error = re.match(r"Server returned (\d{3}):", str(exc))
            if not error:
                raise
    # Unlinked or suspended accounts are rejected before opening a browser.
    expected = [] if error and error[1] == "403" else [True]
    if [result.result() for result in visits] != expected:
        raise RuntimeError("Unexpected number or outcome of browser visits")
    if error:
        if not existed and ticket.exists():
            raise RuntimeError("Failed login saved a ticket")
        sys.exit("Server returned " + error[1])
    if ticket.stat().st_mode & 0o777 != 0o600 or "ticket" in output.getvalue():
        raise RuntimeError("Workstation ticket exposure")
    print(output.getvalue(), end="")


if __name__ == "__main__":
    main()
