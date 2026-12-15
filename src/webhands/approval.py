"""Human approval workflow for blocked, resumable single actions (e.g. Publish)."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .browser import BrowserDriver
from .errors import WebHandsError
from .models import (
    STATUS_APPROVAL_REQUIRED,
    STATUS_POLICY_BLOCKED,
    STATUS_SETUP_ERROR,
    STATUS_VERIFICATION_FAILED,
    STATUS_VERIFIED,
    TaskSpec,
)
from .policy import (
    SecretStore,
    approval_request_fingerprint,
    display_url,
    element_signature,
    normalize_url,
    truncate,
)
from .trace import TraceWriter
from .verifier import verify_checks


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _claim_execution(path: Path, marker: dict[str, Any]) -> bool:
    try:
        handle = path.open("x", encoding="utf-8")
    except FileExistsError:
        return False
    try:
        handle.write(json.dumps(marker, ensure_ascii=False, indent=2) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    finally:
        handle.close()
    return True


def build_approval_request(
    spec: TaskSpec,
    driver: BrowserDriver,
    action: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    secrets = getattr(driver, "secrets", None)
    if not isinstance(secrets, SecretStore):
        secrets = SecretStore()
    clean_action = dict(action)
    clean_action["tool"] = clean_action.get("tool") or "click"
    page_url = clean_action.get("page_url") or driver.get_url()
    clean_action["page_url"] = secrets.redact(normalize_url(str(page_url)))
    clean_action["element"] = element_signature(clean_action.get("element") or {}, secrets=secrets)
    clean_action["reason"] = truncate(secrets.redact(str(clean_action.get("reason") or reason)), 300)
    request = {
        "version": 1,
        "task_name": spec.name,
        "tab_id": driver.tab_id,
        "target_url": spec.target_url,
        "allowed_url_prefixes": list(spec.allowed_url_prefixes),
        "verify": spec.verify,
        "action": clean_action,
        "reason": truncate(secrets.redact(str(reason)), 300),
        "created_at": _now(),
    }
    request["fingerprint"] = approval_request_fingerprint(request)
    return request


def write_approval_request(run_dir: str | Path, request: dict[str, Any]) -> Path:
    path = Path(run_dir) / "approval_request.json"
    _write_json(path, request)
    return path


def approve_run(
    run_dir: str | Path,
    fingerprint: str,
    cdp_url: str,
    secrets: SecretStore | None = None,
) -> dict[str, Any]:
    """Attempt at most one previously blocked action after an explicit human approval."""
    run_dir = Path(run_dir)
    request_path = run_dir / "approval_request.json"
    if not request_path.is_file():
        return {"status": STATUS_SETUP_ERROR, "error": "approval_request.json not found", "verification": []}
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
    except Exception:
        return {"status": STATUS_SETUP_ERROR, "error": "approval_request.json is invalid", "verification": []}
    if not isinstance(request, dict):
        return {"status": STATUS_SETUP_ERROR, "error": "approval_request.json is invalid", "verification": []}

    try:
        expected_fingerprint = approval_request_fingerprint(request)
    except Exception:
        return {"status": STATUS_SETUP_ERROR, "error": "approval_request.json is invalid", "verification": []}
    if request.get("fingerprint") != fingerprint or expected_fingerprint != fingerprint:
        return {
            "status": STATUS_APPROVAL_REQUIRED,
            "error": "Approval fingerprint mismatch; review the request again",
            "verification": [],
        }

    action = request.get("action")
    prefixes = request.get("allowed_url_prefixes")
    verification_checks = request.get("verify")
    if (
        request.get("version") != 1
        or not isinstance(request.get("tab_id"), str)
        or not request["tab_id"]
        or not isinstance(action, dict)
        or action.get("tool") != "click"
        or not isinstance(action.get("target"), str)
        or not action["target"]
        or not isinstance(action.get("page_url"), str)
        or not action["page_url"]
        or not isinstance(action.get("element"), dict)
        or not isinstance(prefixes, list)
        or not prefixes
        or not all(isinstance(item, str) and item.strip() for item in prefixes)
        or not isinstance(verification_checks, list)
        or not verification_checks
        or not all(isinstance(item, dict) for item in verification_checks)
    ):
        return {
            "status": STATUS_SETUP_ERROR,
            "error": "approval_request.json is incomplete or unsupported",
            "verification": [],
        }

    execution_path = run_dir / "approval_execution.json"
    if execution_path.exists():
        return {
            "status": STATUS_APPROVAL_REQUIRED,
            "error": "Approval execution marker already exists; refusing to execute twice",
            "verification": [],
        }

    secrets = secrets or SecretStore()
    trace = TraceWriter(run_dir / "trace.jsonl", secrets)
    driver: BrowserDriver | None = None
    marker_owned = False
    marker: dict[str, Any] = {
        "status": "started",
        "fingerprint": fingerprint,
        "task_name": request.get("task_name"),
        "started_at": _now(),
    }
    result: dict[str, Any] = {"status": STATUS_SETUP_ERROR, "verification": []}

    try:
        driver = BrowserDriver(cdp_url, list(prefixes), secrets=secrets)
        driver.connect()
        driver.attach(tab_id=request.get("tab_id"))
        expected_url = normalize_url(str(action.get("page_url", "")))
        actual_url = secrets.redact(normalize_url(driver.get_url()))
        if actual_url != expected_url:
            result = {
                "status": STATUS_POLICY_BLOCKED,
                "error": "Page URL changed since approval was requested",
                "fingerprint": fingerprint,
                "verification": [],
            }
            trace.event("approval_rejected", reason="stale_url", fingerprint=fingerprint)
            return trace.clean(result)

        target = action["target"]
        try:
            info = driver.element_info_for_ref(target)
        except WebHandsError as exc:
            result = {
                "status": STATUS_POLICY_BLOCKED,
                "error": f"Approved element is no longer available: {type(exc).__name__}",
                "fingerprint": fingerprint,
                "verification": [],
            }
            trace.event("approval_rejected", reason="stale_element", fingerprint=fingerprint)
            return trace.clean(result)

        if element_signature(info, secrets=secrets) != action.get("element"):
            result = {
                "status": STATUS_POLICY_BLOCKED,
                "error": "Element changed since approval was requested; review the task again",
                "fingerprint": fingerprint,
                "verification": [],
            }
            trace.event("approval_rejected", reason="stale_element", fingerprint=fingerprint)
            return trace.clean(result)

        if not _claim_execution(execution_path, marker):
            result = {
                "status": STATUS_APPROVAL_REQUIRED,
                "error": "Approval execution marker already exists; refusing to execute twice",
                "verification": [],
            }
            trace.event("approval_rejected", reason="already_executed", fingerprint=fingerprint)
            return trace.clean(result)
        marker_owned = True

        trace.event("approval_granted", fingerprint=fingerprint, task=request.get("task_name"), target=target)
        try:
            message = driver.click_approved(
                target,
                expected_element=action["element"],
                expected_url=expected_url,
            )
        except WebHandsError as exc:
            result = {
                "status": STATUS_POLICY_BLOCKED,
                "error": truncate(str(exc), 300),
                "fingerprint": fingerprint,
                "verification": [],
                "execution_attempted": True,
            }
            trace.event("approval_execution_failed", fingerprint=fingerprint, error=result["error"])
            return trace.clean(result)

        try:
            driver.wait(0.5)
        except Exception:
            pass
        verification = verify_checks(verification_checks, driver, driver.secrets)
        all_verified = bool(verification) and all(item.get("passed") for item in verification)
        status = STATUS_VERIFIED if all_verified else STATUS_VERIFICATION_FAILED
        result = {
            "status": status,
            "fingerprint": fingerprint,
            "task_name": request.get("task_name"),
            "message": truncate(message, 300),
            "verification": verification,
            "page_url": display_url(driver.get_url()),
            "executed_at": _now(),
            "execution_attempted": True,
        }
        if not all_verified:
            result["error"] = "independent verification failed after approved action"
        trace.event(
            "approval_executed",
            fingerprint=fingerprint,
            status=status,
            verification_passed=[c.get("passed") for c in verification],
        )
        return trace.clean(result)
    except WebHandsError as exc:
        result = {
            "status": STATUS_SETUP_ERROR,
            "error": truncate(str(exc), 300),
            "fingerprint": fingerprint,
            "verification": [],
            "execution_attempted": marker_owned,
        }
        trace.event("approval_execution_failed", fingerprint=fingerprint, error=result["error"])
        return trace.clean(result)
    except Exception as exc:
        result = {
            "status": STATUS_SETUP_ERROR,
            "error": truncate(f"{type(exc).__name__}: {exc}", 300),
            "fingerprint": fingerprint,
            "verification": [],
            "execution_attempted": marker_owned,
        }
        trace.event("approval_execution_failed", fingerprint=fingerprint, error=type(exc).__name__)
        return trace.clean(result)
    finally:
        if driver is not None:
            driver.disconnect()
        trace.close()
        if marker_owned:
            marker["status"] = (
                "done" if result.get("status") in (STATUS_VERIFIED, STATUS_VERIFICATION_FAILED) else "failed"
            )
            marker["result_status"] = result.get("status")
            marker["finished_at"] = _now()
            _write_json(execution_path, marker)
