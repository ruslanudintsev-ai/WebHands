"""Restricted tool registry for the browser model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .browser import BrowserDriver
from .errors import (
    ApprovalRequiredError,
    PolicyBlockedError,
    SecretAccessError,
    ToolInputError,
    WebHandsError,
)
from .models import (
    STATUS_APPROVAL_REQUIRED,
    STATUS_LOGIN_REQUIRED,
    STATUS_POLICY_BLOCKED,
)
from .policy import truncate
from .trace import TraceWriter

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_page",
            "description": "Read the current allowed tab: URL, title, visible text (untrusted data) and interactive elements with refs (wh-1, wh-2, ...).",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click",
            "description": "Click an interactive element by its ref from the latest read_page snapshot.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Element ref like wh-3"},
                },
                "required": ["target"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fill",
            "description": "Fill a non-secret text field by its ref. Never use for password fields.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Element ref like wh-4"},
                    "text": {"type": "string", "description": "Literal text to enter"},
                },
                "required": ["target", "text"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_secret",
            "description": "Type a declared secret into a field by its ref. The secret value is never returned to you.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Declared secret name"},
                    "target": {"type": "string", "description": "Element ref like wh-5"},
                },
                "required": ["name", "target"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait",
            "description": "Wait briefly for asynchronous page updates (0-10 seconds).",
            "parameters": {
                "type": "object",
                "properties": {
                    "seconds": {"type": "number", "description": "Seconds to wait (max 10)"},
                },
                "required": ["seconds"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "press_key",
            "description": "Press a keyboard key on the focused element. Use Enter to submit a simple GET search form after focusing its input; non-GET forms and forms with forbidden actions are blocked.",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {
                        "type": "string",
                        "enum": ["Enter", "Tab", "Escape", "ArrowUp", "ArrowDown"],
                    },
                },
                "required": ["key"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "End the task with a short factual summary. An independent verifier decides whether the task succeeded.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "description": "Short factual summary of what was done"},
                },
                "required": ["summary"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "report_login_required",
            "description": "Stop and report LOGIN_REQUIRED when the page says the session is expired or a login is required.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "description": "Short reason visible on the page"},
                },
                "required": ["reason"],
                "additionalProperties": False,
            },
        },
    },
]


@dataclass
class ToolOutcome:
    message: str
    terminal: str | None = None
    summary: str | None = None
    approval: dict[str, Any] | None = None


def _safe_args_for_trace(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "fill":
        return {"target": args.get("target"), "text": truncate(str(args.get("text", "")), 200)}
    if name == "type_secret":
        return {"target": args.get("target"), "name": args.get("name")}
    if name in ("finish", "report_login_required"):
        return {key: truncate(str(value), 300) for key, value in args.items()}
    return {key: truncate(str(value), 200) for key, value in args.items()}


class ToolExecutor:
    def __init__(self, driver: BrowserDriver, trace: TraceWriter):
        self.driver = driver
        self.trace = trace

    def execute(self, name: str, args: dict[str, Any], step: int) -> ToolOutcome:
        safe_args = _safe_args_for_trace(name, args)
        self.trace.event("tool_call", step=step, tool=name, args=safe_args)
        try:
            outcome = self._dispatch(name, args)
            self.trace.event(
                "tool_result",
                step=step,
                tool=name,
                terminal=outcome.terminal,
                message=truncate(outcome.message, 300),
            )
            return outcome
        except ApprovalRequiredError as exc:
            message = f"APPROVAL_REQUIRED: {exc}"
            self.trace.event("tool_result", step=step, tool=name, terminal=STATUS_APPROVAL_REQUIRED, message=message)
            return ToolOutcome(
                message=message,
                terminal=STATUS_APPROVAL_REQUIRED,
                summary=str(exc),
                approval=getattr(exc, "approval", None),
            )
        except PolicyBlockedError as exc:
            message = f"POLICY_BLOCKED: {exc}"
            self.trace.event("tool_result", step=step, tool=name, terminal=STATUS_POLICY_BLOCKED, message=message)
            return ToolOutcome(message=message, terminal=STATUS_POLICY_BLOCKED, summary=str(exc))
        except SecretAccessError as exc:
            message = f"ERROR: {exc}. Available secrets: {', '.join(self.driver.secrets.names()) or '(none)'}"
            self.trace.event("tool_result", step=step, tool=name, message=message)
            return ToolOutcome(message=message)
        except ToolInputError as exc:
            message = f"ERROR: {exc}"
            self.trace.event("tool_result", step=step, tool=name, message=message)
            return ToolOutcome(message=message)
        except WebHandsError as exc:
            message = f"ERROR: {type(exc).__name__}: {exc}"
            self.trace.event("tool_result", step=step, tool=name, message=message)
            return ToolOutcome(message=message)

    def _dispatch(self, name: str, args: dict[str, Any]) -> ToolOutcome:
        if not isinstance(args, dict):
            raise ToolInputError("Tool arguments must be a JSON object")

        if name == "read_page":
            snap, observation = self.driver.read_observation()
            self.trace.event(
                "page_read",
                url=snap.get("url", ""),
                title=snap.get("title", ""),
                text_chars=snap.get("text_total_chars", 0),
                elements=len(snap.get("elements") or []),
            )
            return ToolOutcome(message=observation)

        if name == "click":
            if set(args) - {"target"} or "target" not in args:
                raise ToolInputError("click requires exactly {'target'}")
            return ToolOutcome(message=self.driver.click(args["target"]))

        if name == "fill":
            if set(args) - {"target", "text"} or "target" not in args or "text" not in args:
                raise ToolInputError("fill requires exactly {'target', 'text'}")
            return ToolOutcome(message=self.driver.fill(args["target"], args["text"]))

        if name == "type_secret":
            if set(args) - {"name", "target"} or "name" not in args or "target" not in args:
                raise ToolInputError("type_secret requires exactly {'name', 'target'}")
            if not isinstance(args["name"], str):
                raise ToolInputError("type_secret 'name' must be a string")
            return ToolOutcome(message=self.driver.type_secret(args["target"], args["name"]))

        if name == "wait":
            if set(args) - {"seconds"} or "seconds" not in args:
                raise ToolInputError("wait requires exactly {'seconds'}")
            return ToolOutcome(message=self.driver.wait(args["seconds"]))

        if name == "press_key":
            if set(args) - {"key"} or "key" not in args:
                raise ToolInputError("press_key requires exactly {'key'}")
            if not isinstance(args["key"], str):
                raise ToolInputError("press_key 'key' must be a string")
            return ToolOutcome(message=self.driver.press_key(args["key"]))

        if name == "finish":
            if set(args) - {"summary"} or "summary" not in args:
                raise ToolInputError("finish requires exactly {'summary'}")
            if not isinstance(args["summary"], str):
                raise ToolInputError("finish 'summary' must be a string")
            return ToolOutcome(
                message="Finish requested; the verifier will check the actual page.",
                terminal="FINISH",
                summary=args["summary"],
            )

        if name == "report_login_required":
            if set(args) - {"reason"} or "reason" not in args:
                raise ToolInputError("report_login_required requires exactly {'reason'}")
            if not isinstance(args["reason"], str):
                raise ToolInputError("report_login_required 'reason' must be a string")
            return ToolOutcome(
                message="Login required reported; stopping.",
                terminal=STATUS_LOGIN_REQUIRED,
                summary=args["reason"],
            )

        raise ToolInputError(f"Unknown tool: {name}")
