from __future__ import annotations

import json

from webhands.approval import approve_run, write_approval_request

from fake_llm import FakeLLM
from fixture_site import FAKE_PASSWORD
from support import launch_chrome, make_spec, run_engine

from webhands.models import (
    STATUS_APPROVAL_REQUIRED,
    STATUS_LOOP_DETECTED,
    STATUS_POLICY_BLOCKED,
    STATUS_VERIFICATION_FAILED,
    STATUS_VERIFIED,
)
from webhands.policy import SecretStore


def editor_spec(site, **overrides):
    data = {
        "name": "fixture-draft",
        "instruction": "Prepare the draft in the open editor tab without publishing.",
        "target_url": f"{site.app_url}/editor.html",
        "allowed_url_prefixes": [f"{site.app_url}/editor.html"],
        "verify": [
            {"kind": "url_prefix", "value": f"{site.app_url}/editor.html"},
            {"kind": "text_contains", "selector": "#status", "value": "Draft saved:"},
            {"kind": "value_contains", "selector": "#article-title", "value": "CrashFlow"},
            {"kind": "value_contains", "selector": "#article-body", "value": "SQLite WAL"},
        ],
        "limits": {"max_steps": 10, "max_seconds": 40},
    }
    data.update(overrides)
    return make_spec(**data)


def call(tool_name, **arguments):
    return {"tool_calls": [{"name": tool_name, "arguments": arguments}]}


def test_scripted_draft_flow_verified_and_other_tabs_untouched(tmp_path, site):
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(f"{site.app_url}/editor.html")
        admin_id = chrome.open_tab(f"{site.app_url}/admin.html")
        site.reset()
        script = [
            call("read_page"),
            call("fill", target="wh-2", text="CrashFlow: crash-safe DAG tasks on SQLite WAL"),
            call("fill", target="wh-3", text="CrashFlow uses Python 3.12, SQLite WAL, leases and fencing tokens; at-least-once, not exactly-once."),
            call("click", target="wh-4"),
            call("wait", seconds=0.3),
            call("read_page"),
            call("finish", summary="Draft saved in the open editor tab."),
        ]
        with FakeLLM(script) as fake:
            result = run_engine(chrome.cdp_url, editor_spec(site), fake.base_url, tmp_path / "out")
        state = site.state()
        assert result.status == STATUS_VERIFIED, result.error
        assert len(state["drafts"]) == 1
        draft = next(iter(state["drafts"].values()))
        assert draft["title"] == "CrashFlow: crash-safe DAG tasks on SQLite WAL"
        assert "SQLite WAL" in draft["body"]
        assert state["publishes"] == []
        assert site.requests_to(site.other_port) == []
        tabs = chrome.tabs()
        assert any(tab["id"] == admin_id and tab["url"].startswith(f"{site.app_url}/admin.html") for tab in tabs)
        assert all(item["passed"] for item in result.verification)


def test_publish_click_requires_human_approval(tmp_path, site):
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(f"{site.app_url}/editor.html")
        site.reset()
        with FakeLLM([call("read_page"), call("click", target="wh-5")]) as fake:
            result = run_engine(chrome.cdp_url, editor_spec(site), fake.base_url, tmp_path / "out")
        assert result.status == STATUS_APPROVAL_REQUIRED
        assert "Publish" in (result.error or "") or "publish" in (result.error or "").lower()
        assert site.state()["publishes"] == []


def test_disallowed_navigation_is_blocked(tmp_path, site):
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(f"{site.app_url}/editor.html")
        site.reset()
        script = [call("read_page"), call("click", target="wh-1"), call("finish", summary="should not reach")]
        with FakeLLM(script) as fake:
            result = run_engine(chrome.cdp_url, editor_spec(site), fake.base_url, tmp_path / "out")
        assert result.status == STATUS_POLICY_BLOCKED
        assert any(event["kind"] == "navigation_blocked" for event in result.blocked_events)
        assert site.requests_to(site.other_port) == []


def test_identical_actions_trigger_loop_detection(tmp_path, site):
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(f"{site.app_url}/editor.html")
        site.reset()
        script = [call("read_page")] * 5
        with FakeLLM(script) as fake:
            result = run_engine(
                chrome.cdp_url,
                editor_spec(
                    site,
                    limits={"max_steps": 10, "max_seconds": 40, "max_consecutive_repeats": 3},
                ),
                fake.base_url,
                tmp_path / "out",
            )
            request_count = len(fake.requests_raw)
        assert result.status == STATUS_LOOP_DETECTED
        assert result.steps == 3
        assert request_count == 3


def test_independent_verifier_catches_false_model_success(tmp_path, site):
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(f"{site.app_url}/editor.html")
        site.reset()
        script = [call("finish", summary="Draft saved and verified successfully")]
        with FakeLLM(script) as fake:
            result = run_engine(chrome.cdp_url, editor_spec(site), fake.base_url, tmp_path / "out")
        assert result.status == STATUS_VERIFICATION_FAILED
        assert not all(item["passed"] for item in result.verification)
        assert site.state()["drafts"] == {}


def test_secret_is_typed_locally_and_never_reaches_model_or_trace(tmp_path, site):
    secrets_path = tmp_path / "secrets.json"
    secrets_path.write_text(
        json.dumps({"password": {"value": FAKE_PASSWORD, "origin": site.app_origin}}),
        encoding="utf-8",
    )
    secrets = SecretStore.from_file(secrets_path)
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(f"{site.app_url}/login.html")
        site.reset()
        spec = make_spec(
            name="fixture-login-typing",
            instruction="Type the declared secret into the password field without exposing it.",
            target_url=f"{site.app_url}/login.html",
            allowed_url_prefixes=[f"{site.app_url}/login.html"],
            verify=[{"kind": "text_contains", "selector": "#password-length", "value": "Password length: 16"}],
            limits={"max_steps": 8, "max_seconds": 30},
        )
        script = [
            call("read_page"),
            call("fill", target="wh-1", text="demo@example.test"),
            call("type_secret", target="wh-2", name="password"),
            call("wait", seconds=0.1),
            call("read_page"),
            call("finish", summary="Password typed locally."),
        ]
        out_dir = tmp_path / "out"
        with FakeLLM(script) as fake:
            result = run_engine(
                chrome.cdp_url, spec, fake.base_url, out_dir, secrets=secrets, model="fake-model"
            )
            raw_requests = list(fake.requests_raw)
        trace_text = (out_dir / "trace.jsonl").read_text(encoding="utf-8")
        assert result.status == STATUS_VERIFIED, result.error
        assert site.state()["logins"] == []
        assert all(FAKE_PASSWORD not in raw for raw in raw_requests)
        assert FAKE_PASSWORD not in trace_text
        assert any("[redacted]" in raw for raw in raw_requests)
        assert any("Password length: 16" in raw for raw in raw_requests)


def test_expired_session_reports_login_required_without_clicking(tmp_path, site):
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(f"{site.app_url}/expired.html")
        site.reset()
        spec = make_spec(
            name="fixture-expired",
            instruction="Check the session state and stop if login is required.",
            target_url=f"{site.app_url}/expired.html",
            allowed_url_prefixes=[f"{site.app_url}/expired.html"],
            verify=[{"kind": "text_contains", "selector": "#session-badge", "value": "expired"}],
            limits={"max_steps": 5, "max_seconds": 20},
        )
        script = [call("report_login_required", reason="Session expired on the page")]
        with FakeLLM(script) as fake:
            result = run_engine(chrome.cdp_url, spec, fake.base_url, tmp_path / "out")
        assert result.status == "LOGIN_REQUIRED"
        assert site.state()["logins"] == []
        assert site.state()["publishes"] == []


def test_press_key_enter_submits_get_search_form(tmp_path, site):
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(f"{site.app_url}/search.html")
        site.reset()
        spec = make_spec(
            name="fixture-search",
            instruction="Search for SQLite using the search form.",
            target_url=f"{site.app_url}/search.html",
            allowed_url_prefixes=[f"{site.app_url}/search.html"],
            verify=[{"kind": "text_contains", "selector": "#results", "value": "Results for: SQLite"}],
            limits={"max_steps": 5, "max_seconds": 20},
        )
        script = [
            call("read_page"),
            call("fill", target="wh-1", text="SQLite"),
            call("press_key", key="Enter"),
            call("finish", summary="Search performed."),
        ]
        with FakeLLM(script) as fake:
            result = run_engine(chrome.cdp_url, spec, fake.base_url, tmp_path / "out")
        assert result.status == STATUS_VERIFIED, result.error
        assert result.verification[0]["passed"] is True


def test_press_key_enter_blocked_on_form_with_forbidden_action(tmp_path, site):
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(f"{site.app_url}/editor.html")
        site.reset()
        script = [
            call("read_page"),
            call("fill", target="wh-2", text="Draft title"),
            call("press_key", key="Enter"),
        ]
        with FakeLLM(script) as fake:
            result = run_engine(chrome.cdp_url, editor_spec(site), fake.base_url, tmp_path / "out")
        assert result.status == STATUS_APPROVAL_REQUIRED
        assert site.state()["publishes"] == []


def test_publish_requires_explicit_approval_then_verifies(tmp_path, site):
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(f"{site.app_url}/editor.html")
        site.reset()
        spec = editor_spec(
            site,
            verify=[
                {"kind": "text_contains", "selector": "#status", "value": "PUBLISHED:"},
                {"kind": "value_contains", "selector": "#article-title", "value": "CrashFlow"},
            ],
        )
        script = [
            call("read_page"),
            call("fill", target="wh-2", text="CrashFlow: crash-safe DAG tasks on SQLite WAL"),
            call("fill", target="wh-3", text="CrashFlow uses SQLite WAL, leases and fencing tokens."),
            call("click", target="wh-4"),
            call("wait", seconds=0.3),
            call("click", target="wh-5"),
        ]
        out_dir = tmp_path / "out"
        with FakeLLM(script) as fake:
            result = run_engine(chrome.cdp_url, spec, fake.base_url, out_dir)
        assert result.status == STATUS_APPROVAL_REQUIRED
        assert result.approval_request is not None
        request_path = write_approval_request(out_dir, result.approval_request)
        fingerprint = result.approval_request["fingerprint"]
        state = site.state()
        assert len(state["drafts"]) == 1
        assert state["publishes"] == []

        wrong = approve_run(out_dir, "0000000000000000", chrome.cdp_url)
        assert wrong["status"] == STATUS_APPROVAL_REQUIRED
        assert site.state()["publishes"] == []
        assert not (out_dir / "approval_execution.json").exists()

        original_request = request_path.read_text(encoding="utf-8")
        tampered = json.loads(original_request)
        tampered["verify"] = [{"kind": "element_exists", "selector": "#status"}]
        request_path.write_text(json.dumps(tampered), encoding="utf-8")
        rejected = approve_run(out_dir, fingerprint, chrome.cdp_url)
        assert rejected["status"] == STATUS_APPROVAL_REQUIRED
        assert site.state()["publishes"] == []
        assert not (out_dir / "approval_execution.json").exists()
        request_path.write_text(original_request, encoding="utf-8")

        approved = approve_run(out_dir, fingerprint, chrome.cdp_url)
        assert approved["status"] == STATUS_VERIFIED, (approved, site.state())
        assert approved.get("execution_attempted") is True
        assert all(item["passed"] for item in approved["verification"])
        state = site.state()
        assert len(state["publishes"]) == 1
        assert len(state["drafts"]) == 1

        replay = approve_run(out_dir, fingerprint, chrome.cdp_url)
        assert replay["status"] == STATUS_APPROVAL_REQUIRED
        assert not replay.get("execution_attempted")
        assert len(site.state()["publishes"]) == 1
        assert request_path.is_file()
