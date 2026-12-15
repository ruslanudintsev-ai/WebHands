"""Deterministic fake OpenAI-compatible LLM server for functional/security tests."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable


class FakeLLM:
    def __init__(self, script: list[Any] | Callable[[dict], dict]):
        self.script = script
        self._lock = threading.Lock()
        self.requests_raw: list[str] = []
        self.requests: list[dict] = []
        self._index = 0
        self._server: ThreadingHTTPServer | None = None
        self._call_counter = 0

    @property
    def base_url(self) -> str:
        if self._server is None:
            raise RuntimeError("FakeLLM is not started")
        return f"http://127.0.0.1:{self._server.server_address[1]}/v1"

    def _next_response(self, request_data: dict) -> dict:
        with self._lock:
            if callable(self.script):
                return self.script(request_data)
            index = self._index
            self._index += 1
            if index >= len(self.script):
                return {"content": "script exhausted"}
            return self.script[index]

    def start(self) -> "FakeLLM":
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
                try:
                    parsed = json.loads(raw)
                except Exception:
                    parsed = {}
                with fake._lock:
                    fake.requests_raw.append(raw)
                    fake.requests.append(parsed)
                response = fake._next_response(parsed)
                message: dict[str, Any] = {
                    "role": "assistant",
                    "content": response.get("content", ""),
                }
                tool_calls = response.get("tool_calls") or []
                if tool_calls:
                    out_calls = []
                    for call in tool_calls:
                        with fake._lock:
                            fake._call_counter += 1
                            call_id = f"call_{fake._call_counter}"
                        args = call.get("arguments", {})
                        if not isinstance(args, str):
                            args = json.dumps(args, ensure_ascii=False)
                        out_calls.append(
                            {
                                "id": call_id,
                                "type": "function",
                                "function": {"name": call["name"], "arguments": args},
                            }
                        )
                    message["tool_calls"] = out_calls
                body = {
                    "id": "fake-chatcmpl",
                    "object": "chat.completion",
                    "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                }
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None

    def __enter__(self) -> "FakeLLM":
        return self.start()

    def __exit__(self, *args) -> None:
        self.stop()
