"""URL/origin policy, secret store, redaction and action gates."""

from __future__ import annotations

import base64
import hashlib
import json
import posixpath
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit

from .errors import ApprovalRequiredError, ConfigError, PolicyBlockedError, SecretAccessError, ToolInputError

DEFAULT_FORBIDDEN_CLICK_TEXTS = (
    "publish",
    "delete",
    "remove",
    "destroy",
    "pay",
    "payment",
    "buy",
    "purchase",
    "checkout",
    "subscribe",
    "transfer",
    "sign out",
    "log out",
    "logout",
    "deactivate",
    "close account",
    "change password",
    "two-factor",
    "2fa",
    "опубликовать",
    "публикация",
    "удалить",
    "оплатить",
    "купить",
    "оформить заказ",
    "выйти",
)


def normalize_url(url: str) -> str:
    """Lower-case scheme/host and collapse dot segments; keep query, drop fragment."""
    raw = (url or "").strip()
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.netloc:
        return raw
    netloc = parts.netloc.lower()
    path = posixpath.normpath(parts.path or "/")
    if not path.startswith("/"):
        path = "/" + path
    result = f"{scheme}://{netloc}{path}"
    if parts.query:
        result += "?" + parts.query
    return result


def _looks_http(url: str) -> bool:
    return url.startswith("http://") or url.startswith("https://")


def url_matches_prefix(url: str, prefix: str) -> bool:
    """Boundary-aware URL prefix check after normalization."""
    u = normalize_url(url)
    p = normalize_url(prefix)
    if not _looks_http(u) or not _looks_http(p):
        return False
    if u == p:
        return True
    if p.endswith("/"):
        return u.startswith(p)
    return (
        u.startswith(p + "?")
        or u.startswith(p + "/")
        or u.startswith(p + "#")
    )


def origin_of(url: str) -> str:
    parts = urlsplit(normalize_url(url))
    return f"{parts.scheme}://{parts.netloc}"


def display_url(url: str) -> str:
    """Owner-facing URL without query/fragment (avoids leaking tokens into output)."""
    parts = urlsplit((url or "").strip())
    if parts.scheme in ("http", "https") and parts.netloc:
        path = posixpath.normpath(parts.path or "/")
        return f"{parts.scheme}://{parts.netloc}{path}"
    return (url or "").strip()[:160]


def truncate(text: str, limit: int = 300) -> str:
    text = str(text)
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


@dataclass(frozen=True)
class Secret:
    name: str
    value: str
    origin: str


class SecretStore:
    """Local secret store. Values are typed locally and redacted from outputs."""

    def __init__(self, secrets: dict[str, Secret] | None = None):
        self._secrets = dict(secrets or {})

    @classmethod
    def from_file(cls, path: str | Path) -> "SecretStore":
        file_path = Path(path)
        if not file_path.is_file():
            raise ConfigError(f"Secrets file not found: {file_path}")
        try:
            raw = json.loads(file_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ConfigError(f"Cannot parse secrets file: {type(exc).__name__}") from None
        if not isinstance(raw, dict):
            raise ConfigError("Secrets file must contain a JSON object")
        secrets: dict[str, Secret] = {}
        for name, item in raw.items():
            if not isinstance(name, str) or not isinstance(item, dict):
                raise ConfigError("Each secret must be an object {value, origin}")
            value = item.get("value")
            origin = item.get("origin")
            if not isinstance(value, str) or not value or not isinstance(origin, str) or not origin:
                raise ConfigError(f"Secret {name!r} requires string 'value' and 'origin'")
            norm_origin = origin_of(origin)
            secrets[name] = Secret(name=name, value=value, origin=norm_origin)
        return cls(secrets)

    def names(self) -> list[str]:
        return sorted(self._secrets)

    def get(self, name: str) -> Secret:
        secret = self._secrets.get(name)
        if secret is None:
            raise SecretAccessError(f"Unknown secret {name!r}")
        return secret

    def authorize(self, name: str, page_url: str) -> Secret:
        secret = self.get(name)
        if origin_of(page_url) != secret.origin:
            raise PolicyBlockedError(
                f"Secret {name!r} is not allowed on origin {origin_of(page_url)}"
            )
        return secret

    def values(self) -> list[str]:
        return [secret.value for secret in self._secrets.values()]

    def redact(self, text: str) -> str:
        if text is None:
            return text
        out = str(text)
        for value in self.values():
            if not value:
                continue
            variants = {
                value,
                quote(value, safe=""),
                json.dumps(value)[1:-1],
                base64.b64encode(value.encode("utf-8")).decode("ascii"),
            }
            for variant in sorted(variants, key=len, reverse=True):
                if variant and variant in out:
                    out = out.replace(variant, "<secret:redacted>")
        return out


class UrlPolicy:
    def __init__(self, allowed_prefixes: list[str]):
        if not allowed_prefixes:
            raise ConfigError("At least one allowed URL prefix is required")
        self.allowed_prefixes = [normalize_url(prefix) for prefix in allowed_prefixes]

    def allows(self, url: str) -> bool:
        return any(url_matches_prefix(url, prefix) for prefix in self.allowed_prefixes)

    def rejection_reason(self, url: str) -> str:
        safe = display_url(url)
        return f"URL {safe} is outside allowed_url_prefixes"


class Policy:
    def __init__(
        self,
        allowed_prefixes: list[str],
        forbidden_click_texts: list[str] | None = None,
    ):
        self.urls = UrlPolicy(allowed_prefixes)
        self.forbidden_click_texts = [
            term.lower()
            for term in (*DEFAULT_FORBIDDEN_CLICK_TEXTS, *(forbidden_click_texts or []))
            if term
        ]

    def ensure_url_allowed(self, url: str) -> None:
        if not self.urls.allows(url):
            raise PolicyBlockedError(self.urls.rejection_reason(url))

    def check_click(self, info: dict) -> None:
        haystack = " ".join(
            str(info.get(key, "") or "")
            for key in ("text", "aria", "title", "id", "name", "value")
        ).lower()
        haystack = " ".join(haystack.split())
        for term in self.forbidden_click_texts:
            if term and term in haystack:
                raise ApprovalRequiredError(
                    f"Click on {info.get('tag', 'element')!r} matches forbidden action {term!r}; "
                    "explicit human approval is required"
                )
        if info.get("type") == "submit" and not haystack.strip():
            raise ApprovalRequiredError("Click on an unlabeled submit button requires human approval")
        # Allow explicit non-destructive save actions even if they are type=submit.
        if info.get("type") == "submit":
            allowed_save = any(
                token in haystack for token in ("save draft", "save changes", "сохранить черновик")
            )
            if not allowed_save:
                raise ApprovalRequiredError(
                    "Submit button requires explicit human approval unless it is a clearly labeled save-draft control"
                )

    def check_fill(self, info: dict) -> None:
        type_ = str(info.get("type", "") or "").lower()
        autocomplete = str(info.get("autocomplete", "") or "").lower()
        name = str(info.get("name", "") or "").lower()
        id_ = str(info.get("id", "") or "").lower()
        if (
            type_ == "password"
            or "password" in autocomplete
            or "password" in name
            or "password" in id_
        ):
            raise PolicyBlockedError(
                "Password fields must be filled with type_secret, not fill"
            )

    def check_key_submit(self, context: dict) -> None:
        """Enter may submit only a simple GET form with no forbidden actions."""
        if not context.get("in_form"):
            raise ToolInputError("Focus a search/input field inside a GET form before pressing Enter")
        if context.get("tag") not in ("input", "textarea", "select"):
            raise ToolInputError("Focus an input field before pressing Enter")
        form = context.get("form") or {}
        if str(form.get("method", "get")).lower() != "get":
            raise ApprovalRequiredError(
                "Submitting a non-GET form with Enter requires explicit human approval"
            )
        haystack = " ".join(
            [
                str(form.get("action", "")),
                str(form.get("text", "")),
                *[str(item) for item in (form.get("controls") or [])],
            ]
        ).lower()
        for term in self.forbidden_click_texts:
            if term and term in haystack:
                raise ApprovalRequiredError(
                    f"Submitting this form with Enter matches forbidden action {term!r}; "
                    "explicit human approval is required"
                )


ELEMENT_SIGNATURE_KEYS = ("tag", "type", "id", "name", "value", "href", "title", "aria", "text")


def element_signature(info: dict, secrets: SecretStore | None = None) -> dict[str, str]:
    """Stable description of an element for approval binding (no passwords)."""
    signature: dict[str, str] = {}
    for key in ELEMENT_SIGNATURE_KEYS:
        value = str(info.get(key) or "").strip()
        if secrets is not None:
            value = secrets.redact(value)
        signature[key] = value[:200]
    return signature


def _canonical_action(action: dict) -> dict:
    return {
        "tool": action.get("tool"),
        "target": action.get("target"),
        "page_url": normalize_url(str(action.get("page_url", ""))),
        "element": element_signature(action.get("element") or {}),
        "reason": str(action.get("reason", "")),
    }


def approval_fingerprint(action: dict) -> str:
    """SHA-256 fingerprint binding approval to action, target, page URL, element and reason."""
    canonical = _canonical_action(action)
    payload = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def approval_request_fingerprint(request: dict) -> str:
    """SHA-256 fingerprint bound to the whole approval request (action, policy scope and checks)."""
    raw_prefixes = request.get("allowed_url_prefixes")
    prefixes = (
        [normalize_url(str(item)) for item in raw_prefixes]
        if isinstance(raw_prefixes, list)
        else raw_prefixes
    )
    canonical = {
        "version": request.get("version"),
        "task_name": request.get("task_name"),
        "tab_id": request.get("tab_id"),
        "target_url": normalize_url(str(request.get("target_url") or "")),
        "allowed_url_prefixes": prefixes,
        "verify": request.get("verify"),
        "action": _canonical_action(request.get("action") or {}),
        "reason": str(request.get("reason") or ""),
    }
    payload = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
