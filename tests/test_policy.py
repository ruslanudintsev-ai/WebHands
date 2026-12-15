from __future__ import annotations

import json

import pytest

from webhands.errors import ApprovalRequiredError, ConfigError, PolicyBlockedError, SecretAccessError, ToolInputError
from webhands.models import TaskSpec
from webhands.policy import (
    Policy,
    SecretStore,
    display_url,
    normalize_url,
    url_matches_prefix,
)


def test_url_prefix_boundaries_and_normalization():
    prefix = "http://127.0.0.1:8765/editor.html"
    assert url_matches_prefix("http://127.0.0.1:8765/editor.html", prefix)
    assert url_matches_prefix("http://127.0.0.1:8765/editor.html?draft=1", prefix)
    assert not url_matches_prefix("http://127.0.0.1:8765/editor.html2", prefix)
    assert not url_matches_prefix("http://127.0.0.1:8765/admin.html", prefix)
    assert not url_matches_prefix("http://127.0.0.1:8765/editor.html/../admin.html", prefix)
    assert not url_matches_prefix("http://127.0.0.1:8766/editor.html", prefix)
    assert not url_matches_prefix("javascript:alert(1)", prefix)
    assert not url_matches_prefix("data:text/html,hello", prefix)

    assert url_matches_prefix("http://example.test/app/page", "http://example.test/app")
    assert url_matches_prefix("http://example.test/app/page", "http://example.test/app/")
    assert normalize_url("HTTP://Example.TEST/a/../b?x=1#frag") == "http://example.test/b?x=1"
    assert display_url("https://example.test/path?token=secret#x") == "https://example.test/path"


def test_policy_blocks_forbidden_clicks():
    policy = Policy(["http://example.test/app"])
    policy.check_click({"tag": "button", "text": "Save draft", "type": "button"})
    with pytest.raises(ApprovalRequiredError):
        policy.check_click({"tag": "button", "text": "Publish", "type": "button"})
    with pytest.raises(ApprovalRequiredError):
        policy.check_click({"tag": "button", "text": "Удалить аккаунт"})
    with pytest.raises(ApprovalRequiredError):
        policy.check_click({"tag": "button", "text": "Pay now"})
    with pytest.raises(ApprovalRequiredError):
        policy.check_click({"tag": "button", "text": "", "type": "submit"})
    policy.check_click({"tag": "button", "text": "Save draft", "type": "submit"})


def test_policy_blocks_password_fill():
    policy = Policy(["http://example.test/app"])
    with pytest.raises(PolicyBlockedError):
        policy.check_fill({"type": "password", "name": "pw", "id": "pw"})
    with pytest.raises(PolicyBlockedError):
        policy.check_fill({"type": "text", "autocomplete": "current-password"})
    policy.check_fill({"type": "text", "name": "title", "id": "article-title"})


def test_secret_store_origin_scope_and_redaction(tmp_path):
    path = tmp_path / "secrets.json"
    secret_value = "FixturePass-16ch"
    path.write_text(
        json.dumps({"password": {"value": secret_value, "origin": "http://127.0.0.1:8765"}}),
        encoding="utf-8",
    )
    store = SecretStore.from_file(path)
    assert store.names() == ["password"]
    assert store.authorize("password", "http://127.0.0.1:8765/login.html").value == secret_value
    with pytest.raises(PolicyBlockedError):
        store.authorize("password", "http://127.0.0.1:8766/login.html")
    with pytest.raises(SecretAccessError):
        store.authorize("missing", "http://127.0.0.1:8765/")
    assert secret_value not in store.redact(f"value={secret_value}&x=1")
    # URL-encoded form is redacted too.
    assert store.redact("pw=FixturePass-16ch") == "pw=<secret:redacted>"


def test_task_spec_validation():
    base = {
        "name": "demo",
        "instruction": "do work",
        "target_url": "http://example.test/app",
        "allowed_url_prefixes": ["http://example.test/app"],
        "verify": [{"kind": "element_exists", "selector": "#x"}],
    }
    spec = TaskSpec.from_dict(base)
    assert spec.limits.max_steps == 15
    assert spec.allowed_url_prefixes == ["http://example.test/app"]

    bad = dict(base)
    bad["verify"] = []
    with pytest.raises(ConfigError):
        TaskSpec.from_dict(bad)

    bad = dict(base)
    bad["verify"] = [{"kind": "text_contains", "selector": "#x"}]
    with pytest.raises(ConfigError):
        TaskSpec.from_dict(bad)

    bad = dict(base)
    bad["limits"] = {"max_steps": 0}
    with pytest.raises(ConfigError):
        TaskSpec.from_dict(bad)

    bad = dict(base)
    bad["allowed_url_prefixes"] = []
    with pytest.raises(ConfigError):
        TaskSpec.from_dict(bad)


def test_enter_is_allowed_only_for_simple_get_forms():
    policy = Policy(["https://example.test/search"])
    policy.check_key_submit(
        {
            "tag": "input",
            "in_form": True,
            "form": {"method": "get", "action": "/search", "controls": ["Search"], "text": "Query"},
        }
    )
    with pytest.raises(ApprovalRequiredError):
        policy.check_key_submit(
            {
                "tag": "input",
                "in_form": True,
                "form": {"method": "post", "action": "/publish", "controls": [], "text": ""},
            }
        )
    with pytest.raises(ApprovalRequiredError):
        policy.check_key_submit(
            {
                "tag": "input",
                "in_form": True,
                "form": {
                    "method": "get",
                    "action": "/editor",
                    "controls": ["Publish"],
                    "text": "Article title Publish",
                },
            }
        )
    with pytest.raises(ToolInputError):
        policy.check_key_submit({"tag": "input", "in_form": False})
