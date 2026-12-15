"""Minimal OpenAI-compatible chat-completions client for local and cloud models."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from .errors import ModelError


@dataclass
class LLMResponse:
    assistant_message: dict[str, Any]
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    content: str = ""
    usage: dict[str, Any] = field(default_factory=dict)


class OpenAICompatibleClient:
    """Calls POST {base_url}/chat/completions without extra dependencies."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout: float = 90.0,
        temperature: float = 0.0,
        max_tokens: int | None = 1024,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._api_key = api_key or ""
        self.timeout = timeout
        self.temperature = temperature
        self.max_tokens = max_tokens

    def _endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        timeout: float | None = None,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": self.temperature,
            "stream": False,
        }
        if self.max_tokens is not None:
            payload["max_tokens"] = self.max_tokens
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self._endpoint(),
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        if self._api_key:
            request.add_header("Authorization", f"Bearer {self._api_key}")
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            raise ModelError(f"Model endpoint returned HTTP {exc.code}") from None
        except urllib.error.URLError as exc:
            raise ModelError(f"Cannot reach model endpoint ({type(exc.reason).__name__})") from None
        except TimeoutError:
            raise ModelError("Model request timed out") from None

        try:
            data = json.loads(raw)
            message = data["choices"][0]["message"]
        except Exception:
            raise ModelError("Model endpoint returned an invalid chat-completions response") from None

        tool_calls: list[dict[str, Any]] = []
        for index, call in enumerate(message.get("tool_calls") or []):
            function = call.get("function") or {}
            name = function.get("name")
            if not isinstance(name, str) or not name:
                continue
            arguments = function.get("arguments")
            if arguments is None:
                args_str = "{}"
            elif isinstance(arguments, str):
                args_str = arguments
            else:
                args_str = json.dumps(arguments, ensure_ascii=False)
            tool_calls.append(
                {
                    "id": call.get("id") or f"call_{index + 1}",
                    "type": "function",
                    "function": {"name": name, "arguments": args_str},
                }
            )

        content = message.get("content")
        if content is None:
            content = ""
        assistant: dict[str, Any] = {"role": "assistant", "content": content}
        if tool_calls:
            assistant["tool_calls"] = tool_calls

        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        return LLMResponse(
            assistant_message=assistant,
            tool_calls=tool_calls,
            content=content if isinstance(content, str) else str(content),
            usage=usage,
        )
