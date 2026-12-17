"""Serve one passwordless private LAN room with unguessable invitation links."""

import ipaddress
import json
import socket
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .room import InvalidToken, Refused

STATIC = Path(__file__).with_name("web")
FILES = {"/": ("index.html", "text/html"), "/ui.css": ("ui.css", "text/css"),
         "/invite.js": ("invite.js", "text/javascript"),
         "/app.js": ("app.js", "text/javascript")}


def lan_ip():
    candidates = []
    try:
        candidates.extend(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    # UDP connect selects a route locally without transmitting a packet.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.168.1.1", 9))
            candidates.insert(0, probe.getsockname()[0])
        except OSError:
            pass
    for ip in candidates:
        candidate = ipaddress.IPv4Address(ip)
        if candidate.is_private and not (candidate.is_loopback or candidate.is_unspecified or candidate.is_link_local):
            return ip
    return "127.0.0.1"


def make_server(room, address, port):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(6)

        def log_message(self, *args):
            pass

        def respond(self, status, body, mime="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path not in FILES:
                return self.respond(404, {})
            name, mime = FILES[path]
            self.respond(200, (STATIC / name).read_bytes(), mime)

        def do_POST(self):
            if self.path not in ("/api", "/restore"):
                return self.respond(404, {})
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + self.headers.get("Host", ""):
                return self.respond(403, {"error": "Origin rejected"})
            if self.headers.get_content_type() != "application/json":
                return self.respond(415, {})
            try:
                size = int(self.headers.get("Content-Length", 0))
                limit = 1048576 if self.path == "/restore" else 8192
                if not 0 < size <= limit:
                    return self.respond(413, {})
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict) or (data.get("op") == "restore") != (self.path == "/restore"):
                    raise ValueError
                result = room.request(data)
            except InvalidToken as exc:
                return self.respond(401, {"error": str(exc)})
            except Refused as exc:
                return self.respond(409, {"error": str(exc)})
            except (ValueError, RecursionError):
                return self.respond(400, {"error": "请求或选项无效"})
            self.respond(200, result)

    return ThreadingHTTPServer((address, port), Handler)


def serve(room, address, port, open_browser=False):
    solo = len(room.seats) == 1
    address = address or ("127.0.0.1" if solo else lan_ip())
    try:
        with make_server(room, address, port) as server:
            host = lan_ip() if address == "0.0.0.0" else address
            url = f"http://{host}:{server.server_port}/#"
            if solo:
                print(f"单人远征  {url}{room.owner}", flush=True)
            else:
                print(f"房主专用  {url}{room.owner}\n邀请队友  {url}{room.invite}", flush=True)
            print("房间运行中。保持本窗口打开，按 Ctrl+C 结束。", flush=True)
            if open_browser:
                try:
                    webbrowser.open(url + room.owner)
                except (webbrowser.Error, OSError):
                    print("请在浏览器中打开房主专用链接。", file=sys.stderr)
            if not solo and host.startswith("127."):
                print("仅本机可用。请用 --bind 指定局域网 IP。", file=sys.stderr)
            server.serve_forever()
    finally:
        room.close()
