"""HTTP plumbing shared by the emulated KAIST sign-in (sso.py) and KLMS site (site.py)."""

import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit


@dataclass
class Request:
    method: str
    path: str
    query: list  # [(key, value)] in order
    headers: dict  # lowercase names
    body: bytes

    def arg(self, name, default=None):
        return next((v for k, v in self.query if k == name), default)

    def form(self):
        """[(name, value)] of an urlencoded body."""
        return parse_qsl(self.body.decode(), keep_blank_values=True)

    def cookies(self):
        pairs = (c.strip().partition("=") for c in self.headers.get("cookie", "").split(";") if "=" in c)
        return {name: value for name, _, value in pairs}


@dataclass
class Response:
    body: bytes = b""
    status: int = 200
    content_type: str = "text/html; charset=utf-8"
    headers: list = field(default_factory=list)  # extra [(name, value)], e.g. Set-Cookie, Location
    declared_length: int | None = None  # lie about Content-Length
    chunked: bool = False


def html(text, status=200, headers=()):
    return Response(text.encode(), status, headers=list(headers))


def as_json(value, status=200, headers=()):
    return Response(json.dumps(value, ensure_ascii=False).encode(), status, "application/json", list(headers))


def redirect(location, headers=(), status=303):
    return Response(b"", status, headers=[("Location", location), *headers])


class State:
    """Everything that lives for one server run."""

    def __init__(self):
        self.lock = threading.Lock()
        self.origin = ""  # http://127.0.0.1:PORT
        self.sso_origin = ""  # the same, unless each service has its own address
        self.sessions = {}  # MoodleSession value -> {"sesskey": str, "user": str}
        self.log = []  # one dict per request, in arrival order


def serve(port, handlers, state):
    """Serves until killed. Each handler maps (Request, State) to a Response, or None to pass."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def answer(self):
            parts = urlsplit(self.path)
            length = int(self.headers.get("content-length") or 0)
            request = Request(
                self.command,
                parts.path,
                parse_qsl(parts.query, keep_blank_values=True),
                {k.lower(): v for k, v in self.headers.items()},
                self.rfile.read(length),
            )
            if request.path == "/__log":  # test control: read and clear the request log
                with state.lock:
                    entries, state.log = state.log, []
                return self.send(as_json(entries))
            with state.lock:
                state.log.append({
                    "method": request.method,
                    "target": self.path,
                    "cookies": sorted(request.cookies()),
                    "referer": request.headers.get("referer"),
                    "origin": request.headers.get("origin"),
                    "ajax": request.headers.get("x-requested-with"),
                    "content_type": request.headers.get("content-type"),
                    "body_length": len(request.body),
                })
                response = next((r for h in handlers if (r := h(request, state)) is not None), None)
            self.send(response or html("<html><body>Not found</body></html>", 404))

        def send(self, response):
            self.send_response(response.status)
            self.send_header("Content-Type", response.content_type)
            for name, value in response.headers:
                self.send_header(name, value)
            if response.chunked:
                self.send_header("Transfer-Encoding", "chunked")
            else:
                self.send_header("Content-Length", str(response.declared_length or len(response.body)))
            lying = response.declared_length not in (None, len(response.body))
            if lying:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            if self.command == "HEAD":
                return
            if response.chunked:
                for at in range(0, len(response.body), 4096):
                    piece = response.body[at : at + 4096]
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                self.wfile.write(b"0\r\n\r\n")
            else:
                self.wfile.write(response.body)

        do_GET = do_POST = do_HEAD = answer

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    state.origin = state.sso_origin = f"http://127.0.0.1:{server.server_port}"
    return server
