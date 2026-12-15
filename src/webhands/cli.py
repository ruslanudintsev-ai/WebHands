"""Command-line interface for WebHands."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .approval import approve_run, write_approval_request
from .browser import BrowserDriver, list_open_tabs
from .errors import WebHandsError
from .llm import OpenAICompatibleClient
from .loop import RunResult, run_agent_loop
from .models import STATUS_SETUP_ERROR, STATUS_VERIFIED, TaskSpec
from .policy import SecretStore, display_url, truncate
from .trace import TraceWriter


def _load_task_spec(path: str, args: argparse.Namespace) -> TaskSpec:
    task_path = Path(path)
    data = json.loads(task_path.read_text(encoding="utf-8"))
    spec = TaskSpec.from_dict(data)
    if args.tab_id:
        spec.tab_id = args.tab_id
    if args.max_steps is not None:
        spec.limits.max_steps = args.max_steps
    if args.max_seconds is not None:
        spec.limits.max_seconds = args.max_seconds
    return spec


def _cmd_tabs(args: argparse.Namespace) -> int:
    cdp_url = args.cdp_url or os.environ.get("WEBHANDS_CDP_URL")
    if not cdp_url:
        print("ERROR: --cdp-url or WEBHANDS_CDP_URL is required", file=sys.stderr)
        return 2
    try:
        tabs = list_open_tabs(cdp_url)
    except WebHandsError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    for tab in tabs:
        print(f"{tab['id']}\t{tab['url']}\t{tab['title']}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    cdp_url = args.cdp_url or os.environ.get("WEBHANDS_CDP_URL")
    if not cdp_url:
        print("ERROR: --cdp-url or WEBHANDS_CDP_URL is required", file=sys.stderr)
        return 2

    try:
        spec = _load_task_spec(args.task, args)
    except Exception as exc:
        print(f"ERROR: invalid task spec: {exc}", file=sys.stderr)
        return 2

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    secrets = SecretStore()
    secrets_file = args.secrets_file or os.environ.get("WEBHANDS_SECRETS_FILE")
    result: RunResult | None = None

    if secrets_file:
        try:
            secrets = SecretStore.from_file(secrets_file)
        except WebHandsError as exc:
            result = RunResult(task_name=spec.name, status=STATUS_SETUP_ERROR, error=str(exc), model=args.model)
            (out_dir / "result.json").write_text(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(f"STATUS: {result.status}\nERROR: {result.error}")
            return 2

    trace = TraceWriter(out_dir / "trace.jsonl", secrets)
    driver = BrowserDriver(
        cdp_url,
        spec.allowed_url_prefixes,
        secrets=secrets,
        max_text=spec.limits.max_observation_chars,
    )
    base_url = args.base_url or os.environ.get("WEBHANDS_MODEL_BASE_URL") or "http://127.0.0.1:11434/v1"
    model = args.model or os.environ.get("WEBHANDS_MODEL") or "qwen3:4b-instruct"
    api_key = os.environ.get("WEBHANDS_MODEL_API_KEY")
    if not api_key and ("127.0.0.1" in base_url or "localhost" in base_url):
        api_key = "ollama"

    try:
        driver.connect()
        driver.attach(target_url=spec.target_url, tab_id=spec.tab_id)
        llm = OpenAICompatibleClient(
            base_url=base_url,
            model=model,
            api_key=api_key,
            timeout=spec.limits.request_timeout,
            temperature=args.temperature,
        )
        result = run_agent_loop(spec, llm, driver, trace)
    except WebHandsError as exc:
        error = trace.clean(truncate(str(exc), 300))
        result = RunResult(
            task_name=spec.name,
            status=STATUS_SETUP_ERROR,
            error=error,
            model=model,
            tab_id=driver.tab_id,
            blocked_events=list(driver.blocked_events),
        )
        trace.event("setup_error", error=error)
    except Exception as exc:  # unexpected setup failure must still leave evidence
        error = trace.clean(truncate(f"{type(exc).__name__}: {exc}", 300))
        result = RunResult(
            task_name=spec.name,
            status=STATUS_SETUP_ERROR,
            error=error,
            model=model,
            tab_id=driver.tab_id,
            blocked_events=list(driver.blocked_events),
        )
        trace.event("setup_error", error=error)
    finally:
        driver.disconnect()
        trace.close()

    (out_dir / "result.json").write_text(
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if result.approval_request:
        write_approval_request(out_dir, result.approval_request)
    print(f"STATUS: {result.status}")
    print(f"STEPS: {result.steps}  MODEL_REQUESTS: {result.model_requests}  DURATION: {result.duration_s}s")
    if result.verification:
        state = "PASS" if result.verification_passed else "FAIL"
        print(f"PAGE CHECKS: {state}")
        if result.verification_passed and result.status != STATUS_VERIFIED:
            print("The checked page state was confirmed; the run did not complete successfully.")
        for check in result.verification:
            mark = "PASS" if check.get("passed") else "FAIL"
            print(f"VERIFY {mark} {check.get('kind')}: {truncate(str(check.get('detail', '')), 120)}")
    if result.summary:
        print(f"SUMMARY: {truncate(result.summary, 300)}")
    if result.error:
        print(f"ERROR: {truncate(result.error, 300)}")
    if result.approval_request:
        request = result.approval_request
        action = request.get("action") or {}
        print(f"APPROVAL FINGERPRINT: {request.get('fingerprint')}")
        print(
            "APPROVAL ACTION: "
            f"{action.get('tool')} target={action.get('target')} "
            f"element={truncate(secrets.redact(str((action.get('element') or {}).get('text', ''))), 80)!r} "
            f"url={display_url(str(action.get('page_url') or ''))}"
        )
        print(
            "APPROVE WITH: webhands approve --run-dir "
            f"{out_dir} --fingerprint {request.get('fingerprint')} --cdp-url {cdp_url}"
        )
    print(f"EVIDENCE: {out_dir}")
    return 0 if result.status == STATUS_VERIFIED else 2


def _cmd_approve(args: argparse.Namespace) -> int:
    cdp_url = args.cdp_url or os.environ.get("WEBHANDS_CDP_URL")
    if not cdp_url:
        print("ERROR: --cdp-url or WEBHANDS_CDP_URL is required", file=sys.stderr)
        return 2
    secrets = SecretStore()
    secrets_file = args.secrets_file or os.environ.get("WEBHANDS_SECRETS_FILE")
    if secrets_file:
        try:
            secrets = SecretStore.from_file(secrets_file)
        except WebHandsError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
    run_dir = Path(args.run_dir)
    if not run_dir.is_dir():
        print(f"ERROR: run directory not found: {run_dir}", file=sys.stderr)
        return 2
    result = approve_run(run_dir, args.fingerprint, cdp_url, secrets)
    if result.get("execution_attempted"):
        (run_dir / "approval_result.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(f"STATUS: {result.get('status')}")
    for check in result.get("verification") or []:
        mark = "PASS" if check.get("passed") else "FAIL"
        print(f"VERIFY {mark} {check.get('kind')}: {truncate(str(check.get('detail', '')), 120)}")
    if result.get("message"):
        print(f"MESSAGE: {truncate(str(result['message']), 200)}")
    if result.get("error"):
        print(f"ERROR: {truncate(str(result['error']), 300)}")
    return 0 if result.get("status") == STATUS_VERIFIED else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="webhands", description="Restricted browser agent over CDP")
    sub = parser.add_subparsers(dest="command", required=True)

    tabs = sub.add_parser("tabs", help="List open tabs in an attached browser")
    tabs.add_argument("--cdp-url", help="CDP endpoint, e.g. http://127.0.0.1:9222")
    tabs.set_defaults(func=_cmd_tabs)

    run = sub.add_parser("run", help="Run a task in one pinned, already-open tab")
    run.add_argument("--task", required=True, help="Path to a JSON task specification")
    run.add_argument("--cdp-url", help="CDP endpoint, e.g. http://127.0.0.1:9222")
    run.add_argument("--out", required=True, help="Directory for trace.jsonl and result.json")
    run.add_argument("--model", help="Model name (or WEBHANDS_MODEL)")
    run.add_argument("--base-url", help="OpenAI-compatible base URL (or WEBHANDS_MODEL_BASE_URL)")
    run.add_argument("--secrets-file", help="JSON secret store outside the repository (or WEBHANDS_SECRETS_FILE)")
    run.add_argument("--tab-id", help="Explicit target tab id (overrides task target_url selection)")
    run.add_argument("--max-steps", type=int)
    run.add_argument("--max-seconds", type=float)
    run.add_argument("--temperature", type=float, default=0.0)
    run.set_defaults(func=_cmd_run)

    approve = sub.add_parser("approve", help="Execute one blocked action after explicit human approval")
    approve.add_argument("--run-dir", required=True, help="Run evidence directory containing approval_request.json")
    approve.add_argument("--fingerprint", required=True, help="Approval fingerprint printed by the run")
    approve.add_argument("--cdp-url", help="CDP endpoint, e.g. http://127.0.0.1:9222")
    approve.add_argument("--secrets-file", help="JSON secret store outside the repository (or WEBHANDS_SECRETS_FILE)")
    approve.set_defaults(func=_cmd_approve)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
