"""A local stand-in for the model API and the Notion MCP tools."""

import json
import threading
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from langchain_core.tools import StructuredTool

from notion_bash_agent import agent, shell


@pytest.fixture
def api(monkeypatch, tmp_path_factory):
    requests, calls = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            requests.append(body)
            turn = len(requests) - 1
            call = None
            if turn < len(calls):
                name, arguments = calls[turn]
                call = {
                    "type": "function",
                    "id": f"t{turn}",
                    "function": {"name": name, "arguments": json.dumps(arguments)},
                }
            reply = {
                "id": "m1",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": None if call else "done",
                            "tool_calls": [call] if call else None,
                        },
                        "finish_reason": "tool_calls" if call else "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 1,
                    "total_tokens": 11,
                    "prompt_tokens_details": {"cached_tokens": 4},
                },
            }
            data = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("NVIDIA_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("NVIDIA_API_KEY", "test")
    monkeypatch.setenv("NVIDIA_USAGE_TELEMETRY_ENABLED", "false")
    shells = ThreadingHTTPServer(("127.0.0.1", 0), shell.Shell)
    threading.Thread(target=shells.serve_forever, daemon=True).start()
    monkeypatch.setenv("SHELL_URL", f"http://127.0.0.1:{shells.server_port}")
    monkeypatch.setenv("SHELL_DIR", str(tmp_path_factory.mktemp("shell")))
    yield requests, calls
    server.shutdown()
    shells.shutdown()


@pytest.fixture(autouse=True)
def fake_notion(monkeypatch):
    monkeypatch.setattr(agent, "notion_tools", fake_notion_tools)


@asynccontextmanager
async def fake_notion_tools():
    async def search(**arguments):
        return [{"type": "text", "text": json.dumps({"results": [arguments]})}], None

    yield [
        StructuredTool(
            name="API-post-search",
            description="Notion | Search by title\nError Responses:",
            # A list of types crashes langchain-quickjs unless it is rewritten.
            args_schema={"type": "object", "properties": {"query": {"type": ["string", "null"]}}},
            response_format="content_and_artifact",
            coroutine=search,
        )
    ]
