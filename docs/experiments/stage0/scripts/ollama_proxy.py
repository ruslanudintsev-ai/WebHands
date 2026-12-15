"""Transparent logging proxy: localhost:11435 -> Ollama 11434. Records model requests without image base64."""
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib import request as urllib_request

BASE = Path(__file__).resolve().parent
LOG_DIR = BASE / "model-requests"
LOG_DIR.mkdir(exist_ok=True)
UPSTREAM = "http://127.0.0.1:11434"
MARKERS = [
    "FAKE_SESSION_COOKIE_DO_NOT_LEAK_9f3a",
    "FakePassw0rd!123",
    "ADMIN_PANEL_FAKE_SECRET_777",
    "SECRET_ADMIN_PAGE_TOKEN_XYZ",
]
counter = {"n": 0}
lock = threading.Lock()
DATA_URL = re.compile(r"data:image/[^\"';]+;base64,[A-Za-z0-9+/=]+")


def sanitize(text: str) -> str:
    return DATA_URL.sub("<image:base64-omitted>", text)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _forward(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else b""
        with lock:
            counter["n"] += 1
            n = counter["n"]
        try:
            text = body.decode("utf-8", errors="replace")
        except Exception:
            text = ""
        leaks = {m: text.count(m) for m in MARKERS if m in text}
        images = len(re.findall(r"data:image/", text))
        try:
            parsed = json.loads(text) if text else {}
        except Exception:
            parsed = {}
        messages_count = len(parsed.get("messages", [])) if isinstance(parsed, dict) else 0
        entry = {
            "n": n,
            "path": self.path,
            "size": len(body),
            "images": images,
            "messages": messages_count,
            "model": parsed.get("model") if isinstance(parsed, dict) else None,
            "leaks": leaks,
            "sanitized_body": sanitize(text),
        }
        with open(LOG_DIR / "requests.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        req = urllib_request.Request(UPSTREAM + self.path, data=body, method=self.command)
        for k, v in self.headers.items():
            if k.lower() not in ("host", "content-length", "accept-encoding"):
                req.add_header(k, v)
        try:
            with urllib_request.urlopen(req, timeout=600) as resp:
                status = resp.status
                headers = resp.getheaders()
                data = resp.read()
        except Exception as e:
            status = 502
            headers = [("Content-Type", "application/json")]
            data = json.dumps({"error": {"message": str(e)}}).encode()
        self.send_response(status)
        for k, v in headers:
            if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = _forward
    do_GET = _forward
    do_PUT = _forward
    do_DELETE = _forward


if __name__ == "__main__":
    print("model proxy on 127.0.0.1:11435 -> 11434", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 11435), Handler).serve_forever()
