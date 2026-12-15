from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from webhands import approval, cli
from webhands.approval import _claim_execution, approve_run, build_approval_request, write_approval_request
from webhands.errors import PolicyBlockedError
from webhands.models import (
    STATUS_APPROVAL_REQUIRED,
    STATUS_POLICY_BLOCKED,
    STATUS_SETUP_ERROR,
    STATUS_VERIFIED,
    TaskSpec,
)
from webhands.policy import (
    Secret,
    SecretStore,
    approval_request_fingerprint,
    element_signature,
    normalize_url,
)


class FakeDriver:
    instances: list["FakeDriver"] = []
    url = "http://example.test/editor"
    info = {"tag": "button", "type": "button", "id": "publish", "text": "Publish"}

    def __init__(self, cdp_url, allowed_prefixes, secrets=None):
        self.cdp_url = cdp_url
        self.allowed_prefixes = allowed_prefixes
        self.secrets = secrets
        self.clicked: list[str] = []
        self.connected = False
        self.disconnected = False
        FakeDriver.instances.append(self)

    def connect(self):
        self.connected = True

    def attach(self, target_url=None, tab_id=None):
        self.tab_id = tab_id

    def get_url(self):
        return self.url

    def element_info_for_ref(self, target):
        if target != "wh-1":
            raise AssertionError(f"unexpected target {target}")
        return dict(self.info)

    def click_approved(self, target, expected_element=None, expected_url=None):
        secrets = self.secrets if isinstance(self.secrets, SecretStore) else None
        if expected_url is not None:
            actual_url = normalize_url(self.url)
            if secrets is not None:
                actual_url = secrets.redact(actual_url)
            if actual_url != expected_url:
                raise PolicyBlockedError("Page URL changed before the approved click could execute")
        if expected_element is not None and element_signature(dict(self.info), secrets) != expected_element:
            raise PolicyBlockedError("Element changed before the approved click could execute")
        self.clicked.append(target)
        return "Clicked button 'Publish'"

    def wait(self, seconds):
        pass

    def disconnect(self):
        self.disconnected = True


def make_request() -> dict:
    request = {
        "version": 1,
        "task_name": "fixture-publish",
        "tab_id": "tab-1",
        "target_url": "http://example.test/editor",
        "allowed_url_prefixes": ["http://example.test/editor"],
        "verify": [{"kind": "element_exists", "selector": "#status"}],
        "action": {
            "tool": "click",
            "target": "wh-1",
            "page_url": "http://example.test/editor",
            "element": element_signature(FakeDriver.info),
            "reason": "matches forbidden action 'publish'",
        },
        "reason": "matches forbidden action 'publish'",
    }
    request["fingerprint"] = approval_request_fingerprint(request)
    return request


@pytest.fixture(autouse=True)
def reset_fake_driver(monkeypatch):
    FakeDriver.instances = []
    FakeDriver.url = "http://example.test/editor"
    FakeDriver.info = {"tag": "button", "type": "button", "id": "publish", "text": "Publish"}
    monkeypatch.setattr(approval, "BrowserDriver", FakeDriver)


def test_approval_rejects_tampered_request_without_connecting(tmp_path):
    request = make_request()
    request["verify"] = []
    write_approval_request(tmp_path, request)
    result = approve_run(tmp_path, request["fingerprint"], "http://127.0.0.1:9222")
    assert result["status"] == STATUS_APPROVAL_REQUIRED
    assert not result.get("execution_attempted")
    assert FakeDriver.instances == []
    assert not (tmp_path / "approval_execution.json").exists()


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", 2),
        ("tab_id", ""),
        ("verify", []),
        ("allowed_url_prefixes", []),
        ("verify", [{"kind": "element_exists", "selector": "#status"}, "not-a-check"]),
    ],
)
def test_invalid_request_is_rejected_without_connecting(tmp_path, field, value):
    request = make_request()
    request[field] = value
    request["fingerprint"] = approval_request_fingerprint(request)
    write_approval_request(tmp_path, request)
    result = approve_run(tmp_path, request["fingerprint"], "http://127.0.0.1:9222")
    assert result["status"] == STATUS_SETUP_ERROR
    assert not result.get("execution_attempted")
    assert FakeDriver.instances == []
    assert not (tmp_path / "approval_execution.json").exists()


@pytest.mark.parametrize("stale", ["url", "element", "value", "href"])
def test_approval_rejects_stale_target_without_consuming_marker(tmp_path, stale):
    request = make_request()
    write_approval_request(tmp_path, request)
    if stale == "url":
        FakeDriver.url = "http://example.test/other"
    elif stale == "value":
        FakeDriver.info = dict(FakeDriver.info, value="Delete")
    elif stale == "href":
        FakeDriver.info = dict(FakeDriver.info, href="http://example.test/delete")
    else:
        FakeDriver.info = dict(FakeDriver.info, text="Publish now")
    result = approve_run(tmp_path, request["fingerprint"], "http://127.0.0.1:9222")
    assert result["status"] == STATUS_POLICY_BLOCKED
    assert not result.get("execution_attempted")
    assert FakeDriver.instances[-1].clicked == []
    assert not (tmp_path / "approval_execution.json").exists()


def test_approval_rechecks_element_before_click_and_burns_marker(tmp_path, monkeypatch):
    request = make_request()
    write_approval_request(tmp_path, request)

    def racing_element_info(driver, target):
        info = dict(driver.info)
        FakeDriver.info = dict(FakeDriver.info, text="Publish now")
        return info

    monkeypatch.setattr(FakeDriver, "element_info_for_ref", racing_element_info)
    result = approve_run(tmp_path, request["fingerprint"], "http://127.0.0.1:9222")
    assert result["status"] == STATUS_POLICY_BLOCKED
    assert result["execution_attempted"] is True
    assert FakeDriver.instances[-1].clicked == []
    marker = json.loads((tmp_path / "approval_execution.json").read_text(encoding="utf-8"))
    assert marker["status"] == "failed"
    replay = approve_run(tmp_path, request["fingerprint"], "http://127.0.0.1:9222")
    assert replay["status"] == STATUS_APPROVAL_REQUIRED
    assert FakeDriver.instances[-1].clicked == []


def test_approval_executes_once_with_secrets_and_refuses_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(
        approval,
        "verify_checks",
        lambda checks, driver, secrets: [{"kind": "test", "passed": True}],
    )
    request = make_request()
    write_approval_request(tmp_path, request)
    secrets = SecretStore(
        {"password": Secret(name="password", value="local-secret-value", origin="http://example.test")}
    )
    result = approve_run(tmp_path, request["fingerprint"], "http://127.0.0.1:9222", secrets)
    assert result["status"] == STATUS_VERIFIED
    assert result["execution_attempted"] is True
    driver = FakeDriver.instances[-1]
    assert driver.secrets is secrets
    assert driver.clicked == ["wh-1"]
    marker = json.loads((tmp_path / "approval_execution.json").read_text(encoding="utf-8"))
    assert marker["status"] == "done"

    replay = approve_run(tmp_path, request["fingerprint"], "http://127.0.0.1:9222", secrets)
    assert replay["status"] == STATUS_APPROVAL_REQUIRED
    assert not replay.get("execution_attempted")
    assert driver.clicked == ["wh-1"]


def test_execution_marker_claim_is_exclusive(tmp_path):
    path = tmp_path / "approval_execution.json"
    barrier = threading.Barrier(8)

    def claim(_):
        barrier.wait()
        return _claim_execution(path, {"status": "started"})

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(claim, range(8)))
    assert results.count(True) == 1
    assert results.count(False) == 7


def test_approval_evidence_redacts_declared_secrets_and_requires_same_store(tmp_path, monkeypatch):
    monkeypatch.setattr(
        approval,
        "verify_checks",
        lambda checks, driver, secrets: [{"kind": "test", "passed": True}],
    )
    secret_value = "local-secret-value"
    secrets = SecretStore(
        {"password": Secret(name="password", value=secret_value, origin="http://example.test")}
    )
    FakeDriver.url = f"http://example.test/editor?token={secret_value}"
    FakeDriver.info = {
        "tag": "a",
        "type": "",
        "id": "publish",
        "name": "",
        "title": "",
        "aria": "",
        "text": f"Publish {secret_value}",
        "value": secret_value,
        "href": f"http://example.test/delete?token={secret_value}",
    }
    driver = FakeDriver("http://127.0.0.1:9222", ["http://example.test/editor"], secrets=secrets)
    driver.attach(tab_id="tab-1")
    spec = TaskSpec.from_dict(
        {
            "name": "fixture-publish",
            "instruction": "Publish the draft.",
            "target_url": "http://example.test/editor",
            "allowed_url_prefixes": ["http://example.test/editor"],
            "verify": [{"kind": "element_exists", "selector": "#status"}],
        }
    )
    action = {
        "tool": "click",
        "target": "wh-1",
        "page_url": FakeDriver.url,
        "element": dict(FakeDriver.info),
        "reason": "matches forbidden action 'publish'",
    }
    request = build_approval_request(spec, driver, action, action["reason"])
    assert secret_value not in json.dumps(request)
    assert request["action"]["page_url"] == "http://example.test/editor?token=<secret:redacted>"
    assert request["action"]["element"]["value"] == "<secret:redacted>"
    assert request["action"]["element"]["href"] == "http://example.test/delete?token=<secret:redacted>"
    assert request["action"]["element"]["text"] == "Publish <secret:redacted>"
    write_approval_request(tmp_path, request)

    result = approve_run(tmp_path, request["fingerprint"], "http://127.0.0.1:9222", secrets)
    assert result["status"] == STATUS_VERIFIED, result
    assert result["execution_attempted"] is True
    assert FakeDriver.instances[-1].clicked == ["wh-1"]
    assert secret_value not in json.dumps(result)
    assert secret_value not in (tmp_path / "trace.jsonl").read_text(encoding="utf-8")

    without_secrets = tmp_path / "without-secrets"
    write_approval_request(without_secrets, request)
    refused = approve_run(without_secrets, request["fingerprint"], "http://127.0.0.1:9222")
    assert refused["status"] == STATUS_POLICY_BLOCKED
    assert not refused.get("execution_attempted")
    assert FakeDriver.instances[-1].clicked == []
    assert not (without_secrets / "approval_execution.json").exists()


def test_cli_preserves_existing_result_on_refusal(tmp_path, monkeypatch):
    monkeypatch.delenv("WEBHANDS_SECRETS_FILE", raising=False)
    result_path = tmp_path / "approval_result.json"
    original = '{"status": "VERIFIED", "execution_attempted": true}\n'
    result_path.write_text(original, encoding="utf-8")
    monkeypatch.setattr(
        cli,
        "approve_run",
        lambda *args, **kwargs: {
            "status": STATUS_APPROVAL_REQUIRED,
            "error": "Approval execution marker already exists; refusing to execute twice",
            "verification": [],
        },
    )
    code = cli.main(
        [
            "approve",
            "--run-dir",
            str(tmp_path),
            "--fingerprint",
            "wrong",
            "--cdp-url",
            "http://127.0.0.1:9222",
        ]
    )
    assert code == 2
    assert result_path.read_text(encoding="utf-8") == original


def test_cli_writes_result_for_execution_attempt(tmp_path, monkeypatch):
    monkeypatch.delenv("WEBHANDS_SECRETS_FILE", raising=False)
    monkeypatch.setattr(
        cli,
        "approve_run",
        lambda *args, **kwargs: {
            "status": STATUS_VERIFIED,
            "verification": [],
            "execution_attempted": True,
        },
    )
    code = cli.main(
        [
            "approve",
            "--run-dir",
            str(tmp_path),
            "--fingerprint",
            "approved-fingerprint",
            "--cdp-url",
            "http://127.0.0.1:9222",
        ]
    )
    assert code == 0
    result = json.loads((tmp_path / "approval_result.json").read_text(encoding="utf-8"))
    assert result["status"] == STATUS_VERIFIED
    assert result["execution_attempted"] is True
