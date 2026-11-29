"""Stand-in for the frontend/backend containers in test_ssr_cache.py.

Runs inside the nginx base image (python3 ships there for certbot), so the test
pulls no other image. Like the real frontend, it sets the df-locale cookie
when the request has none. It reports the build id in the shared volume as its
instance, so a test can tell which build rendered a page.
"""

import http.server
import os
import re
import sys
import threading
from pathlib import Path

INSTANCE = os.environ["STUB_INSTANCE"]
BUILD_ID = Path("/run/df/frontend-build-id")
_lock = threading.Lock()
_served = 0


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        global _served
        with _lock:
            _served += 1
            n = _served
        try:
            instance = BUILD_ID.read_text().strip()
        except OSError:
            instance = INSTANCE
        cookie = self.headers.get("Cookie", "")
        locale = re.search(r"(?:^|;\s*)df-locale=([a-z]+)", cookie)
        session = "1" if re.search(r"(?:^|;\s*)sessionid(?:-\w+)?=", cookie) else "0"
        body = (
            f"instance={instance} n={n} uri={self.path} "
            f"locale={locale.group(1) if locale else '-'} session={session}\n"
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if not locale:
            self.send_header("Set-Cookie", "df-locale=en; Path=/")
        if self.path.startswith("/no-store"):
            self.send_header("Cache-Control", "no-store")
        if self.path.startswith("/set-cookie"):
            self.send_header("Set-Cookie", "seen=1; Path=/")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


http.server.ThreadingHTTPServer(("", int(sys.argv[1])), Handler).serve_forever()
