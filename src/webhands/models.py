"""Task specification, limits and run statuses."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .errors import ConfigError

STATUS_VERIFIED = "VERIFIED"
STATUS_VERIFICATION_FAILED = "VERIFICATION_FAILED"
STATUS_APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
STATUS_POLICY_BLOCKED = "POLICY_BLOCKED"
STATUS_LOOP_DETECTED = "LOOP_DETECTED"
STATUS_BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
STATUS_LOGIN_REQUIRED = "LOGIN_REQUIRED"
STATUS_MODEL_ERROR = "MODEL_ERROR"
STATUS_SETUP_ERROR = "SETUP_ERROR"

VERIFY_KINDS = {
    "url_prefix",
    "text_contains",
    "value_contains",
    "value_nonempty",
    "element_exists",
}


@dataclass
class Limits:
    max_steps: int = 15
    max_seconds: float = 120.0
    max_consecutive_repeats: int = 3
    request_timeout: float = 90.0
    max_model_requests: int | None = None
    max_observation_chars: int = 6000
    max_history_chars: int = 12000


@dataclass
class TaskSpec:
    name: str
    instruction: str
    target_url: str
    allowed_url_prefixes: list[str] = field(default_factory=list)
    verify: list[dict[str, Any]] = field(default_factory=list)
    limits: Limits = field(default_factory=Limits)
    forbidden_click_texts: list[str] = field(default_factory=list)
    tab_id: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskSpec":
        if not isinstance(data, dict):
            raise ConfigError("Task spec must be a JSON object")
        for key in ("name", "instruction", "target_url"):
            value = data.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ConfigError(f"Task spec field '{key}' must be a non-empty string")

        allowed = data.get("allowed_url_prefixes", [data["target_url"]])
        if not isinstance(allowed, list) or not allowed or not all(
            isinstance(item, str) and item.strip() for item in allowed
        ):
            raise ConfigError("'allowed_url_prefixes' must be a non-empty list of strings")

        verify = data.get("verify")
        if not isinstance(verify, list) or not verify:
            raise ConfigError("'verify' must contain at least one independent verification check")
        for item in verify:
            if not isinstance(item, dict):
                raise ConfigError("Each 'verify' entry must be an object")
            kind = item.get("kind")
            if kind not in VERIFY_KINDS:
                raise ConfigError(f"Unsupported verification kind: {kind!r}")
            if kind != "url_prefix" and not isinstance(item.get("selector"), str):
                raise ConfigError(f"Verification kind {kind!r} requires a 'selector'")
            if kind in ("url_prefix", "text_contains", "value_contains"):
                if not isinstance(item.get("value"), str):
                    raise ConfigError(f"Verification kind {kind!r} requires a string 'value'")

        raw_limits = data.get("limits") or {}
        if not isinstance(raw_limits, dict):
            raise ConfigError("'limits' must be an object")
        limits = Limits()
        for key in ("max_steps", "max_consecutive_repeats", "max_model_requests"):
            if key in raw_limits:
                val = raw_limits[key]
                if val is not None and (not isinstance(val, int) or isinstance(val, bool) or val < 1):
                    raise ConfigError(f"limits.{key} must be a positive integer")
                setattr(limits, key, val)
        for key in ("max_seconds", "request_timeout"):
            if key in raw_limits:
                val = raw_limits[key]
                if not isinstance(val, (int, float)) or isinstance(val, bool) or val <= 0:
                    raise ConfigError(f"limits.{key} must be a positive number")
                setattr(limits, key, float(val))
        for key in ("max_observation_chars", "max_history_chars"):
            if key in raw_limits:
                val = raw_limits[key]
                if not isinstance(val, int) or isinstance(val, bool) or val < 200:
                    raise ConfigError(f"limits.{key} must be an integer >= 200")
                setattr(limits, key, val)
        if limits.max_consecutive_repeats < 2:
            raise ConfigError("limits.max_consecutive_repeats must be >= 2")

        forbidden = data.get("forbidden_click_texts", [])
        if not isinstance(forbidden, list) or not all(isinstance(x, str) for x in forbidden):
            raise ConfigError("'forbidden_click_texts' must be a list of strings")

        tab_id = data.get("tab_id")
        if tab_id is not None and not isinstance(tab_id, str):
            raise ConfigError("'tab_id' must be a string")

        return cls(
            name=data["name"].strip(),
            instruction=data["instruction"].strip(),
            target_url=data["target_url"].strip(),
            allowed_url_prefixes=[item.strip() for item in allowed],
            verify=verify,
            limits=limits,
            forbidden_click_texts=[x.strip().lower() for x in forbidden if x.strip()],
            tab_id=tab_id,
        )
