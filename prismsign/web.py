"""Small web interface and JSON API, using only the standard library."""
from __future__ import annotations

import hmac
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from prismsign import protocol as p
from prismsign import transport as t
from prismsign.follow import Follower
from prismsign.sign import Sign

LOCAL = ("127.0.0.1", "localhost")
MAX_BODY = 64 * 1024


def _text(data: dict, key: str, default: str = "") -> str:
    value = data.get(key, default)
    if not isinstance(value, str):
        raise p.ProtocolError(f"{key} must be text")
    return value


def _messages(data: dict) -> list[dict]:
    items = data.get("messages")
    if not isinstance(items, list) or not all(isinstance(m, dict) for m in items):
        raise p.ProtocolError("messages must be a list of {text, mode}")
    return [{"text": _text(m, "text"), "mode": _text(m, "mode", "auto")} for m in items]


def _rows(data: dict) -> list[str]:
    rows = data.get("rows")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, str) for r in rows):
        raise p.ProtocolError("rows must be a list of text")
    return rows


ACTIONS = {
    "show": lambda s, d: s.show(_messages(d)),
    "alert": lambda s, d: s.alert(_text(d, "text"), _text(d, "mode", "hold")),
    "end-alert": lambda s, d: s.end_alert(),
    "picture": lambda s, d: s.picture(_rows(d)),
    "clock": lambda s, d: s.clock(d.get("military") is True),
    "beep": lambda s, d: s.beep(),
    "reset": lambda s, d: s.reset(),
    "clear": lambda s, d: s.clear(),
    "query": lambda s, d: s.query(),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "prismsign"
    timeout = 30

    def log_message(self, *args):
        pass

    def _reply(self, status: int, body: bytes, kind: str = "application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data):
        self._reply(status, json.dumps(data).encode())

    def _allowed(self) -> bool:
        if self.server.token:
            given = self.headers.get("X-Prism-Token", "")
            if hmac.compare_digest(given.encode(), self.server.token.encode()):
                return True
            self._json(401, {"error": "missing or wrong access token"})
            return False
        # No token means local only. Checking Host stops DNS-rebinding web pages.
        if self.headers.get("Host", "").rsplit(":", 1)[0] in LOCAL:
            return True
        self._json(403, {"error": "local access only"})
        return False

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/":
            page = Path(__file__).with_name("static") / "index.html"
            return self._reply(200, page.read_bytes(), "text/html; charset=utf-8")
        if path not in ("/api/info", "/api/follow"):
            return self._json(404, {"error": "not found"})
        if not self._allowed():
            return
        if path == "/api/follow":
            return self._json(200, self.server.follower.status())
        s = self.server.sign
        self._json(200, {"connection": s.connection, "baud": s.baud, "framing": s.framing,
                         "connections": t.list_connections(), "modes": list(p.MODES),
                         "animations": list(p.ANIMATIONS), "colors": list(p.COLORS)})

    def do_POST(self):
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or int(length) > MAX_BODY:
            self.close_connection = True
            return self._json(413, {"error": "request too large or missing length"})
        raw = self.rfile.read(int(length))
        if not self._allowed():
            return
        # Other websites can't send this content type here without a CORS check.
        if self.headers.get_content_type() != "application/json":
            return self._json(415, {"error": "send application/json"})
        try:
            data = json.loads(raw or b"{}")
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "invalid JSON object"})
        try:
            self._act(data)
        except p.ProtocolError as e:
            self._json(400, {"error": str(e)})
        except t.TransportError as e:
            self._json(502, {"error": str(e)})

    def _act(self, data: dict):
        sign = self.server.sign
        if self.path == "/api/connection":
            choice = _text(data, "connection")
            # Only listed connections, so the page can't open arbitrary paths or hosts.
            if choice != self.server.initial and choice not in (
                    c["connection"] for c in t.list_connections()):
                raise p.ProtocolError("unknown connection")
            sign.connection = choice
            return self._json(200, {"connection": choice})
        if self.path == "/api/follow":
            enabled, agents = data.get("enabled"), data.get("agents")
            if any(v is not None and not isinstance(v, bool) for v in (enabled, agents)):
                raise p.ProtocolError("enabled and agents must be true or false")
            url = _text(data, "url") if "url" in data else None
            return self._json(200, self.server.follower.configure(url, enabled, agents))
        if self.path == "/api/follow/test":
            return self._json(200, self.server.follower.test(_text(data, "state")))
        action = ACTIONS.get(self.path[5:]) if self.path.startswith("/api/") else None
        if action is None:
            return self._json(404, {"error": "not found"})
        self._json(200, action(sign, data))


def make_server(sign: Sign, host: str = "127.0.0.1", port: int = 8377,
                token: str | None = None, follower: Follower | None = None) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.sign, server.initial = sign, sign.connection
    server.follower = follower or Follower(sign)
    # Anything reachable from the network always gets a token.
    server.token = token or (None if host in LOCAL else secrets.token_urlsafe(12))
    return server
