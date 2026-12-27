"""A small proxy that adds the Notion token, so no agent or shell needs it.

It only lets through the read calls the arms need. Standard library only.
"""

import http.client
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ALLOWED = [
    (method, re.compile(path))
    for method, path in [
        ("POST", r"/v1/search"),
        ("GET", r"/v1/pages/[\w-]+(/markdown)?"),
        ("GET", r"/v1/blocks/[\w-]+/children"),
        ("POST", r"/v1/data_sources/[\w-]+/query"),
    ]
]
PASS_BACK = ("Content-Type", "Retry-After")


class Gateway(BaseHTTPRequestHandler):
    def forward(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        path = urlsplit(self.path).path
        if path == "/health":
            return self.reply(200, b"{}")
        if not any(self.command == m and p.fullmatch(path) for m, p in ALLOWED):
            message = f"The gateway doesn't allow {self.command} {path}"
            return self.reply(403, json.dumps({"object": "error", "message": message}).encode())
        upstream = urlsplit(os.environ.get("NOTION_UPSTREAM", "https://api.notion.com"))
        secure = upstream.scheme == "https"
        connect = http.client.HTTPSConnection if secure else http.client.HTTPConnection
        connection = connect(upstream.netloc, timeout=60)
        try:
            headers = {
                "Authorization": f"Bearer {os.environ['NOTION_TOKEN']}",
                "Notion-Version": self.headers.get("Notion-Version") or "2026-12-01",
                "Content-Type": "application/json",
            }
            connection.request(self.command, self.path, body or None, headers)
            response = connection.getresponse()
            kept = {name: v for name in PASS_BACK if (v := response.getheader(name))}
            self.reply(response.status, response.read(), kept)
        except OSError as error:
            message = f"The gateway couldn't reach Notion: {type(error).__name__}"
            self.reply(502, json.dumps({"object": "error", "message": message}).encode())
        finally:
            connection.close()

    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = forward

    def reply(self, status: int, body: bytes, headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        for name, value in ({"Content-Type": "application/json"} | (headers or {})).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args) -> None:
        if self.path != "/health":
            super().log_message(format, *args)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Gateway).serve_forever()
