"""Runs the model's commands inside a shell container. Standard library only.

In the container the service is root and commands run as `SHELL_USER`, so a command
can't stop the service, and a reset can stop everything the commands started.
"""

import json
import os
import shutil
import signal
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_OUTPUT = 100_000  # characters


def execute(command: str, timeout: float) -> dict:
    process = subprocess.Popen(
        ["bash", "-c", command],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        cwd=os.environ["SHELL_DIR"],
        user=os.environ.get("SHELL_USER"),
        start_new_session=True,
    )
    note = ""
    try:
        out, err = process.communicate(timeout=timeout)
        code = process.returncode
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        out, err = process.communicate()
        code, note = 124, f"\n\nError: Command timed out after {timeout:g} seconds."
    parts = [out] if out else []
    parts += [f"[stderr] {line}" for line in err.strip().splitlines()]
    output = "\n".join(parts) or "<no output>"
    truncated = len(output) > MAX_OUTPUT
    if truncated:
        output = f"{output[:MAX_OUTPUT]}\n\n... Output truncated at {MAX_OUTPUT} characters."
    if code and not note:
        note = f"\n\nExit code: {code}"
    return {"output": output + note, "exit_code": code, "truncated": truncated}


def reset() -> dict:
    """Stop leftover processes and delete files, so runs can't see each other's work."""
    if user := os.environ.get("SHELL_USER"):
        subprocess.run(["pkill", "-KILL", "-u", user], check=False)
    for folder in {os.environ["SHELL_DIR"], os.environ.get("SHELL_TMP")} - {None}:
        for item in Path(folder).iterdir():
            if item.is_dir() and not item.is_symlink():
                shutil.rmtree(item)
            else:
                item.unlink()
    return {}


class Shell(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # health check
        self.reply({})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.reply(reset() if self.path == "/reset" else execute(**body))

    def reply(self, result: dict) -> None:
        data = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args) -> None:
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), Shell).serve_forever()
