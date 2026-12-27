"""Check what the gateway lets through, using a stand-in for Notion."""

import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from notion_bash_agent.gateway import Gateway


@pytest.fixture
def send(monkeypatch):
    seen = []

    class Notion(BaseHTTPRequestHandler):
        def do_GET(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            seen.append((self.command, self.path, body, dict(self.headers)))
            self.send_response(429)
            self.send_header("Retry-After", "7")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        do_POST = do_GET

        def log_message(self, *args):
            pass

    servers = [ThreadingHTTPServer(("127.0.0.1", 0), handler) for handler in (Notion, Gateway)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("NOTION_UPSTREAM", f"http://127.0.0.1:{servers[0].server_port}")
    monkeypatch.setenv("NOTION_TOKEN", "real-token")

    def send(method, path, body=None, headers=None):
        url = f"http://127.0.0.1:{servers[1].server_port}{path}"
        request = urllib.request.Request(url, body, headers or {}, method=method)
        with pytest.raises(urllib.error.HTTPError) as error:  # the stand-in always says 429
            urllib.request.urlopen(request, timeout=5)
        return error.value, seen

    yield send
    for server in servers:
        server.shutdown()


def test_adds_the_token_and_passes_the_reply_back(send):
    fake = {"Authorization": "Bearer fake", "Notion-Version": "2025-09-03"}
    reply, [(method, path, body, headers)] = send("POST", "/v1/search?x=1", b'{"a": 1}', fake)
    assert (method, path, json.loads(body)) == ("POST", "/v1/search?x=1", {"a": 1})
    assert headers["Authorization"] == "Bearer real-token"
    assert headers["Notion-Version"] == "2025-09-03"
    assert (reply.status, reply.headers["Retry-After"]) == (429, "7")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/v1/users"),
        ("POST", "/v1/pages"),
        ("PATCH", "/v1/pages/abc"),
        ("PATCH", "/v1/pages/abc/markdown"),
        ("DELETE", "/v1/blocks/abc"),
        ("GET", "/v1/pages/../users"),
        ("GET", "//evil.example/v1/pages/abc"),
    ],
)
def test_blocks_everything_else(send, method, path):
    reply, seen = send(method, path, b"{}" if method != "GET" else None)
    assert reply.status == 403
    assert seen == []
