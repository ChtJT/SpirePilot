"""Opt in with SPIREPILOT_HTTP_TESTS=1 when loopback sockets are available."""

import http.client
import json
import os
import threading
import unittest

from spirepilot.room import Room
from spirepilot.server import make_server


@unittest.skipUnless(os.getenv("SPIREPILOT_HTTP_TESTS") == "1", "requires local loopback sockets")
class HttpTests(unittest.TestCase):
    def setUp(self):
        self.room = Room(2, "HTTP", None)
        self.server = make_server(self.room, "127.0.0.1", 0)
        self.loop = threading.Thread(target=self.server.serve_forever, args=(.01,), daemon=True)
        self.loop.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.loop.join(1)
        self.room.close()

    def request(self, method, path, body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.request(method, path, body, headers)
            r = conn.getresponse()
            return r.status, r.headers, r.read().decode()
        finally:
            conn.close()

    def post(self, data, **headers):
        return self.request("POST", "/api", json.dumps(data),
                            **{"Content-Type": "application/json", **headers})

    def test_static_allowlist(self):
        for path in ("/", "/ui.css", "/invite.js", "/app.js"):
            status, headers, body = self.request("GET", path)
            self.assertEqual(status, 200)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertNotIn(self.room.owner, body)
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        for path in ("/.git/config", "/../room.py", "/api", "/prebuilt/SpirePilot.dll",
                     "/prebuilt-ai/SpireSearch.dll", "/ai/weights.json", "/dist/solo/weights.json"):
            self.assertEqual(self.request("GET", path)[0], 404)

    def test_rejects_bad_requests(self):
        self.assertEqual(self.post({"token": "nope", "op": "state"})[0], 401)
        self.assertEqual(self.post({}, Origin="http://unrelated.invalid")[0], 403)
        self.assertEqual(self.post([])[0], 400)
        self.assertEqual(self.post({"excess": "x"*8192})[0], 413)
        self.assertEqual(self.request("POST", "/api", "abc")[0], 415)
        self.assertEqual(self.post({"token": self.room.invite, "op": "start"})[0], 409)

    def test_http_join_and_reconnect(self):
        status, _, body = self.post({"token": self.room.invite, "op": "join",
                                    "name": "队友", "hero": "Regent"})
        self.assertEqual(status, 200)
        token = json.loads(body)["token"]
        status, _, body = self.post({"token": token, "op": "state"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["me"], 2)
        self.assertNotIn(self.room.owner, body)
        self.assertNotIn(token, body)
