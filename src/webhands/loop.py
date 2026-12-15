"""Bounded agent loop with loop detection and independent verification."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from .approval import build_approval_request
from .browser import BrowserDriver
from .errors import ModelError, WebHandsError
from .llm import LLMResponse
from .models import (
    STATUS_APPROVAL_REQUIRED,
    STATUS_BUDGET_EXCEEDED,
    STATUS_LOGIN_REQUIRED,
    STATUS_LOOP_DETECTED,
    STATUS_MODEL_ERROR,
    STATUS_POLICY_BLOCKED,
    STATUS_SETUP_ERROR,
    STATUS_VERIFICATION_FAILED,
    STATUS_VERIFIED,
    TaskSpec,
)
from .policy import display_url, truncate
from .prompts import SYSTEM_PROMPT, build_user_message
from .tools import TOOL_SCHEMAS, ToolExecutor
from .trace import TraceWriter
from .verifier import verify_checks


@dataclass
class RunResult:
    task_name: str
    status: str
    summary: str | None = None
    error: str | None = None
    verification: list[dict[str, Any]] = field(default_factory=list)
    steps: int = 0
    model_requests: int = 0
    duration_s: float = 0.0
    model: str = ""
    tab_id: str | None = None
    blocked_events: list[dict[str, Any]] = field(default_factory=list)
    approval_request: dict[str, Any] | None = None

    @property
    def verification_passed(self) -> bool:
        return bool(self.verification) and all(check.get("passed") for check in self.verification)

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "verification_passed": self.verification_passed}


def compact_messages(messages: list[dict[str, Any]], max_chars: int) -> list[dict[str, Any]]:
    """Keep the recent context but shorten old tool observations to fit the budget."""
    def total_chars(msgs: list[dict[str, Any]]) -> int:
        total = 0
        for m in msgs:
            content = m.get("content")
            if isinstance(content, str):
                total += len(content)
            for call in m.get("tool_calls") or []:
                total += len(json.dumps(call, ensure_ascii=False))
        return total

    if total_chars(messages) <= max_chars:
        return messages
    copied = [dict(m) for m in messages]
    tool_indices = [i for i, m in enumerate(copied) if m.get("role") == "tool"]
    # Keep the most recent 3 tool messages intact, shorten older ones first.
    for index in tool_indices[:-3]:
        content = copied[index].get("content")
        if isinstance(content, str) and len(content) > 300:
            copied[index]["content"] = content[:299] + "…"
        if total_chars(copied) <= max_chars:
            break
    return copied


def _parse_arguments(raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    if isinstance(raw, dict):
        return raw, None
    if not isinstance(raw, str):
        return None, "arguments must be a JSON object string"
    try:
        parsed = json.loads(raw or "{}")
    except Exception:
        return None, "arguments are not valid JSON"
    if not isinstance(parsed, dict):
        return None, "arguments must decode to a JSON object"
    return parsed, None


def run_agent_loop(
    spec: TaskSpec,
    llm,
    driver: BrowserDriver,
    trace: TraceWriter,
) -> RunResult:
    limits = spec.limits
    started = time.monotonic()
    result = RunResult(task_name=spec.name, status=STATUS_SETUP_ERROR, model=getattr(llm, "model", ""))
    result.tab_id = driver.tab_id

    try:
        _, initial_observation = driver.read_observation()
    except WebHandsError as exc:
        result.status = STATUS_SETUP_ERROR
        result.error = truncate(str(exc), 300)
        trace.event("run_finished", status=result.status, error=result.error)
        return result

    initial_observation = truncate(initial_observation, limits.max_observation_chars)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_message(spec, initial_observation)},
    ]
    tools = ToolExecutor(driver, trace)

    terminal: str | None = None
    terminal_summary: str | None = None
    error: str | None = None
    last_signature: str | None = None
    repeats = 0
    no_tool_attempts = 0
    steps = 0
    model_requests = 0

    try:
        for step in range(1, limits.max_steps + 1):
            if time.monotonic() - started > limits.max_seconds:
                terminal = STATUS_BUDGET_EXCEEDED
                error = f"time budget exceeded ({limits.max_seconds:g}s)"
                break
            if limits.max_model_requests is not None and model_requests >= limits.max_model_requests:
                terminal = STATUS_BUDGET_EXCEEDED
                error = f"model request budget exceeded ({limits.max_model_requests})"
                break

            steps = step
            messages = compact_messages(messages, limits.max_history_chars)
            trace.event("model_request", step=step, model=result.model, messages=len(messages))
            try:
                response: LLMResponse = llm.chat(
                    messages, TOOL_SCHEMAS, timeout=limits.request_timeout
                )
            except ModelError as exc:
                terminal = STATUS_MODEL_ERROR
                error = str(exc)
                trace.event("model_error", step=step, error=error)
                break

            model_requests += 1
            trace.event(
                "model_response",
                step=step,
                tool_calls=[c["function"]["name"] for c in response.tool_calls],
                content_chars=len(response.content or ""),
                usage=response.usage,
            )
            messages.append(response.assistant_message)

            if not response.tool_calls:
                no_tool_attempts += 1
                if no_tool_attempts >= 2:
                    terminal = STATUS_MODEL_ERROR
                    error = "model returned no tool calls"
                    break
                messages.append(
                    {
                        "role": "user",
                        "content": "You must call one of the provided tools. Do not answer without a tool call.",
                    }
                )
                continue
            no_tool_attempts = 0

            stop_outer = False
            for call in response.tool_calls:
                name = call["function"]["name"]
                args, parse_error = _parse_arguments(call["function"]["arguments"])
                if parse_error is not None:
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": f"ERROR: {parse_error}",
                        }
                    )
                    trace.event("tool_error", step=step, tool=name, error=parse_error)
                    continue

                signature = json.dumps([name, args], sort_keys=True, ensure_ascii=False)
                if signature == last_signature:
                    repeats += 1
                else:
                    last_signature = signature
                    repeats = 1
                if repeats >= limits.max_consecutive_repeats:
                    terminal = STATUS_LOOP_DETECTED
                    error = f"identical tool call {name} repeated {repeats} times"
                    trace.event("loop_detected", step=step, tool=name, repeats=repeats)
                    stop_outer = True
                    break

                outcome = tools.execute(name, args, step=step)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": outcome.message,
                    }
                )
                if outcome.terminal == "FINISH":
                    terminal = "FINISH"
                    terminal_summary = outcome.summary
                    stop_outer = True
                    break
                if outcome.terminal is not None:
                    terminal = outcome.terminal
                    terminal_summary = outcome.summary
                    if outcome.terminal == STATUS_APPROVAL_REQUIRED and outcome.approval:
                        try:
                            request = build_approval_request(
                                spec, driver, outcome.approval, outcome.summary or str(outcome.message)
                            )
                            result.approval_request = request
                            trace.event(
                                "approval_requested",
                                fingerprint=request["fingerprint"],
                                tool=request["action"].get("tool"),
                                page_url=display_url(str(request["action"].get("page_url") or "")),
                                element=request["action"].get("element"),
                                reason=request.get("reason"),
                            )
                        except Exception as exc:
                            trace.event("approval_request_error", error=type(exc).__name__)
                    stop_outer = True
                    break

            if stop_outer:
                break
        else:
            if terminal is None:
                terminal = STATUS_BUDGET_EXCEEDED
                error = f"step budget exceeded ({limits.max_steps})"
    except WebHandsError as exc:
        terminal = STATUS_SETUP_ERROR
        error = truncate(str(exc), 300)
    finally:
        result.verification = verify_checks(spec.verify, driver, driver.secrets)

    all_verified = result.verification_passed
    if terminal == "FINISH":
        status = STATUS_VERIFIED if all_verified else STATUS_VERIFICATION_FAILED
        if not all_verified and error is None:
            failed = [item.get("kind") for item in result.verification if not item.get("passed")]
            error = f"independent verification failed: {', '.join(failed) or 'no checks'}"
    elif terminal is not None:
        status = terminal
    else:
        status = STATUS_BUDGET_EXCEEDED

    result.status = status
    result.summary = terminal_summary
    if error is None and terminal not in ("FINISH", None):
        error = terminal_summary or f"terminated with status {terminal}"
    result.error = error
    result.steps = steps
    result.model_requests = model_requests
    result.duration_s = round(time.monotonic() - started, 3)
    result.blocked_events = list(driver.blocked_events)
    trace.event(
        "run_finished",
        status=result.status,
        steps=result.steps,
        model_requests=result.model_requests,
        duration_s=result.duration_s,
        error=result.error,
        verification_passed=[c.get("passed") for c in result.verification],
        blocked_events=len(result.blocked_events),
    )
    return result
