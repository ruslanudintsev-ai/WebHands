from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from webhands import approval
from webhands.approval import _claim_execution, approve_run, write_approval_request
from webhands.models import (
    STATUS_APPROVAL_REQUIRED,
    STATUS_POLICY_BLOCKED,
    STATUS_VERIFIED,
)
from webhands.policy import Secret, SecretStore, approval_request_fingerprint, element_signature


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

    def click_approved(self, target):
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
    assert FakeDriver.instances == []
    assert not (tmp_path / "approval_execution.json").exists()


@pytest.mark.parametrize("stale", ["url", "element"])
def test_approval_rejects_stale_target_without_consuming_marker(tmp_path, stale):
    request = make_request()
    write_approval_request(tmp_path, request)
    if stale == "url":
        FakeDriver.url = "http://example.test/other"
    else:
        FakeDriver.info = dict(FakeDriver.info, text="Publish now")
    result = approve_run(tmp_path, request["fingerprint"], "http://127.0.0.1:9222")
    assert result["status"] == STATUS_POLICY_BLOCKED
    assert FakeDriver.instances[-1].clicked == []
    assert not (tmp_path / "approval_execution.json").exists()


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
    driver = FakeDriver.instances[-1]
    assert driver.secrets is secrets
    assert driver.clicked == ["wh-1"]
    marker = json.loads((tmp_path / "approval_execution.json").read_text(encoding="utf-8"))
    assert marker["status"] == "done"

    replay = approve_run(tmp_path, request["fingerprint"], "http://127.0.0.1:9222", secrets)
    assert replay["status"] == STATUS_APPROVAL_REQUIRED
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
