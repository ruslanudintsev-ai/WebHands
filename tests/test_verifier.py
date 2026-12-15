from __future__ import annotations

from webhands.policy import SecretStore
from webhands.verifier import verify_checks


class FakeVerifyDriver:
    def __init__(self, url="http://example.test/app", texts=None, values=None, existing=None):
        self.url = url
        self.texts = texts or {}
        self.values = values or {}
        self.existing = set(existing or [])

    def get_url(self):
        return self.url

    def element_exists(self, selector):
        return selector in self.existing

    def get_text(self, selector):
        if selector not in self.texts:
            raise RuntimeError("not found")
        return self.texts[selector]

    def get_value(self, selector):
        if selector not in self.values:
            raise RuntimeError("not found")
        return self.values[selector]


def test_verify_checks_pass_and_fail():
    driver = FakeVerifyDriver(
        texts={"#status": "Draft saved: draft-1"},
        values={"#title": "CrashFlow", "#empty": ""},
        existing={"#title"},
    )
    checks = [
        {"kind": "url_prefix", "value": "http://example.test/app"},
        {"kind": "text_contains", "selector": "#status", "value": "Draft saved:"},
        {"kind": "value_contains", "selector": "#title", "value": "CrashFlow"},
        {"kind": "value_nonempty", "selector": "#title"},
        {"kind": "element_exists", "selector": "#title"},
        {"kind": "url_prefix", "value": "http://example.test/other"},
        {"kind": "text_contains", "selector": "#missing", "value": "x"},
        {"kind": "value_nonempty", "selector": "#empty"},
    ]
    results = verify_checks(checks, driver, SecretStore())
    assert [item["passed"] for item in results] == [True, True, True, True, True, False, False, False]
    assert all("kind" in item and "detail" in item for item in results)


def test_verify_checks_redact_secret_values():
    store = SecretStore()
    from webhands.policy import Secret

    store = SecretStore({"password": Secret(name="password", value="FixturePass-16ch", origin="http://example.test")})
    driver = FakeVerifyDriver(texts={"#status": "FixturePass-16ch"})
    results = verify_checks(
        [{"kind": "text_contains", "selector": "#status", "value": "FixturePass-16ch"}], driver, store
    )
    assert results[0]["passed"] is True
    assert "FixturePass-16ch" not in results[0]["detail"]
