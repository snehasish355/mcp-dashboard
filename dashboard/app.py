"""The web server. It listens on this PC only (127.0.0.1)."""

from __future__ import annotations

import secrets
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from common.launcher import dashboard_port

from . import mcp_admin, page
from .data import RANGES
from .ui import FORM_TOKEN

LOCAL_NAMES = ("localhost", "127.0.0.1")


class Server(ThreadingHTTPServer):
    # on Windows, address reuse would let a second dashboard share the same port
    allow_reuse_address = False


class Handler(BaseHTTPRequestHandler):
    def _local_host(self) -> bool:
        # refuse other host names, so a web page cannot reach this through DNS tricks
        return self.headers.get("Host", "").split(":")[0] in LOCAL_NAMES

    def _send(self, status: int, body: bytes, kind: str = "text/html") -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        if not self._local_host() or url.path != "/":
            self.send_error(404)
            return
        query = parse_qs(url.query)
        body = page.render(query.get("range", ["all"])[0], query.get("tab", ["daily"])[0],
                           query.get("msg", [""])[0][:200])
        self._send(200, body.encode("utf-8"))

    def do_POST(self):  # noqa: N802
        origin = self.headers.get("Origin")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        # a negative length would make read() wait for ever
        if (not self._local_host() or self.path != "/action" or not 0 <= length <= 4096
                or (origin and urlparse(origin).hostname not in LOCAL_NAMES)):
            self.send_error(403)
            return
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8", "replace")).items()}
        period = form.get("range") if form.get("range") in RANGES else "all"
        ours = secrets.compare_digest(form.get("token", ""), FORM_TOKEN)
        if ours and form.get("action") == "close":
            self._send(200, b"Dashboard closed. It starts again with your next Claude session.", "text/plain")
            threading.Thread(target=self.server.shutdown).start()
            return
        if ours:
            try:
                message = mcp_admin.act(form.get("action", ""), form.get("name", ""))
            except (OSError, subprocess.TimeoutExpired):
                message = "That did not work. Please try again."
        else:
            message = "The page was out of date. Please press the button again."
        self.send_response(303)
        self.send_header("Location", f"/?range={period}&tab=mcp&msg={quote(message)}")
        self.end_headers()

    def log_message(self, *args):
        pass


def main() -> None:
    port = dashboard_port()
    print(f"Token dashboard: http://localhost:{port}   (press Ctrl+C to stop)")
    try:
        server = Server(("127.0.0.1", port), Handler)
        if "--open" in sys.argv:
            webbrowser.open(f"http://localhost:{port}")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        print(f"Could not start on port {port}: {exc}. Is the dashboard already running?")
