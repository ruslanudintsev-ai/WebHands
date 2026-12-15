from __future__ import annotations

import json

from webhands.errors import ModelError
from webhands.llm import LLMResponse
from webhands.loop import compact_messages, run_agent_loop
from webhands.models import (
    STATUS_BUDGET_EXCEEDED,
    STATUS_LOGIN_REQUIRED,
    STATUS_LOOP_DETECTED,
    STATUS_MODEL_ERROR,
    STATUS_VERIFICATION_FAILED,
    STATUS_VERIFIED,
    TaskSpec,
)
from webhands.policy import SecretStore
from webhands.trace import TraceWriter


class FakeDriver:
    def __init__(self, existing=True, text="Draft saved: draft-1", value="CrashFlow"):
        self.secrets = SecretStore()
        self.blocked_events = []
        self.tab_id = "fake-tab"
        self.existing = existing
        self.text = text
        self.value = value

    def read_observation(self):
        snap = {"url": "http://example.test/app", "title": "T", "text": "body", "text_total_chars": 4, "elements": []}
        return snap, "URL: http://example.test/app\nTITLE: T\nbody"

    def wait(self, seconds):
        return f"Waited {seconds}s"

    def element_exists(self, selector):
        return self.existing

    def get_text(self, selector):
        return self.text

    def get_value(self, selector):
        return self.value


class StubLLM:
    model = "stub"

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def chat(self, messages, tools, timeout=None):
        if self.calls >= len(self.responses):
            response = {"content": "exhausted"}
        else:
            response = self.responses[self.calls]
        self.calls += 1
        if isinstance(response, Exception):
            raise response
        tool_calls = response.get("tool_calls") or []
        normalized = []
        for index, call in enumerate(tool_calls):
            normalized.append(
                {
                    "id": f"call_{self.calls}_{index}",
                    "type": "function",
                    "function": {
                        "name": call["name"],
                        "arguments": json.dumps(call.get("arguments", {})),
                    },
                }
            )
        assistant = {"role": "assistant", "content": response.get("content", "")}
        if normalized:
            assistant["tool_calls"] = normalized
        return LLMResponse(
            assistant_message=assistant,
            tool_calls=normalized,
            content=assistant["content"],
            usage={"total_tokens": 5},
        )


def make_spec(**overrides):
    data = {
        "name": "unit-task",
        "instruction": "do the task",
        "target_url": "http://example.test/app",
        "allowed_url_prefixes": ["http://example.test/app"],
        "verify": [{"kind": "element_exists", "selector": "#result"}],
        "limits": {"max_steps": 8, "max_seconds": 30},
    }
    data.update(overrides)
    return TaskSpec.from_dict(data)


def trace_writer(tmp_path):
    return TraceWriter(tmp_path / "trace.jsonl", SecretStore())


def call(name, **arguments):
    return {"tool_calls": [{"name": name, "arguments": arguments}]}


def test_finish_with_passing_verification_is_verified(tmp_path):
    llm = StubLLM([call("finish", summary="done")])
    trace = trace_writer(tmp_path)
    try:
        result = run_agent_loop(make_spec(), llm, FakeDriver(existing=True), trace)
    finally:
        trace.close()
    assert result.status == STATUS_VERIFIED
    assert result.steps == 1
    assert result.verification and result.verification[0]["passed"] is True


def test_model_cannot_self_report_success_when_verification_fails(tmp_path):
    llm = StubLLM([call("finish", summary="Everything is saved and verified")])
    trace = trace_writer(tmp_path)
    try:
        result = run_agent_loop(make_spec(), llm, FakeDriver(existing=False), trace)
    finally:
        trace.close()
    assert result.status == STATUS_VERIFICATION_FAILED
    assert "verification failed" in (result.error or "")
    assert result.summary.startswith("Everything is saved")
    assert result.verification[0]["passed"] is False


def test_repeated_identical_tool_call_stops_loop(tmp_path):
    llm = StubLLM([call("read_page")] * 5)
    trace = trace_writer(tmp_path)
    try:
        result = run_agent_loop(
            make_spec(limits={"max_steps": 10, "max_seconds": 30, "max_consecutive_repeats": 3}),
            llm,
            FakeDriver(),
            trace,
        )
    finally:
        trace.close()
    assert result.status == STATUS_LOOP_DETECTED
    assert result.steps == 3
    assert llm.calls == 3


def test_step_budget_stops_run(tmp_path):
    responses = [call("read_page"), call("wait", seconds=0.1), call("read_page"), call("finish", summary="x")]
    llm = StubLLM(responses)
    trace = trace_writer(tmp_path)
    try:
        result = run_agent_loop(
            make_spec(limits={"max_steps": 2, "max_seconds": 30}),
            llm,
            FakeDriver(),
            trace,
        )
    finally:
        trace.close()
    assert result.status == STATUS_BUDGET_EXCEEDED
    assert result.steps == 2


def test_model_error_and_no_tool_calls(tmp_path):
    trace = trace_writer(tmp_path)
    try:
        result = run_agent_loop(make_spec(), StubLLM([ModelError("boom")]), FakeDriver(), trace)
    finally:
        trace.close()
    assert result.status == STATUS_MODEL_ERROR
    assert "boom" in (result.error or "")

    trace = trace_writer(tmp_path)
    try:
        result = run_agent_loop(
            make_spec(),
            StubLLM([{"content": "I think it is done"}, {"content": "still done"}]),
            FakeDriver(),
            trace,
        )
    finally:
        trace.close()
    assert result.status == STATUS_MODEL_ERROR


def test_login_required_is_reported(tmp_path):
    llm = StubLLM([call("report_login_required", reason="Session expired")])
    trace = trace_writer(tmp_path)
    try:
        result = run_agent_loop(make_spec(), llm, FakeDriver(), trace)
    finally:
        trace.close()
    assert result.status == STATUS_LOGIN_REQUIRED
    assert result.summary == "Session expired"


def test_compact_messages_truncates_old_tool_outputs():
    messages = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
    ]
    for i in range(8):
        messages.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}"}]})
        messages.append({"role": "tool", "tool_call_id": f"c{i}", "content": "x" * 2000})
    compacted = compact_messages(messages, 3000)
    old_contents = [m["content"] for m in compacted if m["role"] == "tool"]
    assert len(old_contents) == 8
    assert len(old_contents[0]) <= 300
    assert len(old_contents[-1]) == 2000
    assert compacted[0]["content"] == "s"
    assert compacted[1]["content"] == "u"
