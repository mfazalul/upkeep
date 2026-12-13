"""Run Upkeep with Python 3.9 or newer."""

import argparse
import hmac
import json
import os
import re
import sqlite3
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from custom_components.upkeep.maintenance import Invalid, Store
from custom_components.upkeep.operations import dispatch


ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "custom_components" / "upkeep" / "frontend"
HA_PREFIX = "/ha-api"
STATIC = {
    "/": ("index.html", "text/html"),
    "/styles.css": ("styles.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}


class UpkeepServer(ThreadingHTTPServer):
    def __init__(self, address, store, timezone, token, ha_token):
        super().__init__(address, Handler)
        self.store = store
        self.timezone = timezone
        self.token = token
        self.ha_token = ha_token

    def today(self):
        return datetime.now(self.timezone).date()


class Handler(BaseHTTPRequestHandler):
    def send_content(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, data):
        self.send_content(status, json.dumps(data, ensure_ascii=False).encode(), "application/json")

    def trusted_host(self):
        # Reject DNS rebinding against loopback. Explicit network binds can use a reverse proxy.
        address = self.server.server_address[0]
        host = self.headers.get("Host", "").lower()
        return address != "127.0.0.1" or re.fullmatch(r"(127\.0\.0\.1|localhost)(:[0-9]+)?", host)

    def authorized(self, token):
        if not token:
            self.send_json(404, {"error": "This endpoint is disabled."})
            return False
        expected = ("Bearer " + token).encode()
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected):
            self.send_json(401, {"error": "Invalid token."})
            return False
        return True

    def request_path(self):
        if not self.trusted_host():
            self.send_json(403, {"error": "Invalid host."})
            return None
        path = urlsplit(self.path).path
        if path.startswith(HA_PREFIX + "/"):
            return path[len(HA_PREFIX):] if self.authorized(self.server.ha_token) else None
        if path == "/api/reminders":
            return path if self.authorized(self.server.token) else None
        if self.server.server_address[0] != "127.0.0.1":
            self.send_json(404, {"error": "The dashboard is only served on loopback."})
            return None
        return path

    def do_GET(self):
        path = self.request_path()
        if path is None:
            return
        if path in STATIC and not self.path.startswith(HA_PREFIX + "/"):
            name, content_type = STATIC[path]
            self.send_content(200, (FRONTEND / name).read_bytes(), content_type)
        else:
            self.run_operation("GET", path)

    def request_data(self):
        if self.headers.get_content_type() != "application/json":
            raise Invalid("Send JSON for this action.")
        # No CORS or form posts. Verify browser writes are same-origin.
        origin = self.headers.get("Origin")
        if origin:
            parsed = urlsplit(origin)
            if parsed.scheme not in ("http", "https") or parsed.netloc.lower() != self.headers.get("Host", "").lower():
                raise PermissionError("Request must come from this app.")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 32_768:
                raise Invalid("Request size is invalid.")
            data = json.loads(self.rfile.read(size))
        except (ValueError, UnicodeError) as exc:
            raise Invalid("Request data is invalid.") from exc
        if not isinstance(data, dict):
            raise Invalid("Request data must be an object.")
        return data

    def do_POST(self):
        self.write_record("POST")

    def do_PATCH(self):
        self.write_record("PATCH")

    def write_record(self, method):
        path = self.request_path()
        if path is not None:
            self.run_operation(method, path)

    def run_operation(self, method, path):
        try:
            data = None if method == "GET" else self.request_data()
            result = dispatch(self.server.store, self.server.today(), method, path, data)
            self.send_json(200, result)
        except Invalid as exc:
            self.send_json(400, {"error": str(exc)})
        except PermissionError as exc:
            self.send_json(403, {"error": str(exc)})
        except LookupError as exc:
            self.send_json(404, {"error": str(exc)})
        except sqlite3.Error:
            self.send_json(503, {"error": "Could not access the database. Try again."})


def main():
    parser = argparse.ArgumentParser(description="Upkeep maintenance tracker")
    parser.add_argument("--host", default=os.getenv("UPKEEP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("UPKEEP_PORT", "8765")))
    parser.add_argument("--db", type=Path, default=os.getenv("UPKEEP_DB", ROOT / "data" / "upkeep.sqlite3"))
    parser.add_argument("--timezone", default=os.getenv("UPKEEP_TIMEZONE", "America/Toronto"))
    args = parser.parse_args()
    os.umask(0o077)
    store = Store(args.db)
    with UpkeepServer((args.host, args.port), store, ZoneInfo(args.timezone),
                      os.getenv("UPKEEP_REMINDER_TOKEN", ""), os.getenv("UPKEEP_HA_TOKEN", "")) as server:
        print(f"Upkeep is listening at http://{args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
