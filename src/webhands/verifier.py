"""Independent verification of task results against actual page state."""

from __future__ import annotations

from typing import Any

from .browser import BrowserDriver
from .policy import display_url, truncate, url_matches_prefix


def verify_checks(
    checks: list[dict[str, Any]],
    driver: BrowserDriver,
    secrets=None,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    redact = secrets.redact if secrets else (lambda text: text)
    for check in checks:
        kind = check.get("kind", "")
        selector = check.get("selector")
        expected = check.get("value")
        passed = False
        detail = ""
        try:
            if kind == "url_prefix":
                actual_url = driver.get_url()
                passed = url_matches_prefix(actual_url, expected)
                detail = f"url={display_url(actual_url)}"
            elif kind == "text_contains":
                text = driver.get_text(selector)
                passed = expected in text
                detail = truncate(redact(text), 200)
            elif kind == "value_contains":
                value = driver.get_value(selector)
                passed = expected in value
                detail = truncate(redact(value), 200)
            elif kind == "value_nonempty":
                value = driver.get_value(selector)
                passed = bool(value.strip())
                detail = f"length={len(value)}"
            elif kind == "element_exists":
                passed = driver.element_exists(selector)
                detail = f"selector={selector}"
            else:
                detail = f"unsupported check kind: {kind}"
        except Exception as exc:
            passed = False
            detail = truncate(redact(f"{type(exc).__name__}: {exc}"), 200)
        entry: dict[str, Any] = {"kind": kind, "passed": bool(passed), "detail": detail}
        if selector is not None:
            entry["selector"] = selector
        if expected is not None:
            entry["value"] = expected
        results.append(entry)
    return results
