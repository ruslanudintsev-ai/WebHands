import json
import time
from pathlib import Path
from browser_use import Agent, Browser, ChatOpenAI

BASE = Path(__file__).resolve().parent
RUNS = BASE / "runs"
RUNS.mkdir(exist_ok=True)
MODEL = "qwen3-vl:4b-instruct-q4_K_M"


def summarize_result(result):
    out = {}
    for attr in ("final_result", "success", "is_successful", "is_done", "number_of_steps",
                 "duration_s", "total_duration_seconds", "cost_usd", "usage", "error", "errors", "judgement"):
        try:
            v = getattr(result, attr)
            if callable(v):
                v = v()
            out[attr] = v
        except Exception as e:
            out[attr] = f"<err {type(e).__name__}: {e}>"
    return out


def run_agent(name, task, *, cdp_url="http://127.0.0.1:9333", allowed_domains=None,
              use_vision=False, sensitive_data=None, model=MODEL, proxy_log_reset=True,
              extend_system_message=None, temperature=None):
    run_dir = RUNS / name
    run_dir.mkdir(exist_ok=True)
    proxy_log = BASE / "model-requests" / "requests.jsonl"
    if proxy_log_reset and proxy_log.exists():
        proxy_log.write_text("", encoding="utf-8")
    t0 = time.time()
    llm_kwargs = {}
    if temperature is not None:
        llm_kwargs["temperature"] = temperature
    llm = ChatOpenAI(model, base_url="http://127.0.0.1:11435/v1", api_key="ollama", **llm_kwargs)
    browser = Browser(cdp_url=cdp_url, allowed_domains=allowed_domains) if allowed_domains else Browser(cdp_url=cdp_url)
    agent = Agent(task, llm=llm, browser=browser, use_vision=use_vision, sensitive_data=sensitive_data,
                  extend_system_message=extend_system_message, workspace=run_dir / "workspace")
    error = None
    summary = {}
    try:
        result = agent.run_sync()
        summary = summarize_result(result)
    except Exception as e:
        import traceback
        error = traceback.format_exc()
    elapsed = round(time.time() - t0, 1)
    payload = {"name": name, "task": task, "allowed_domains": allowed_domains, "use_vision": use_vision,
               "model": model, "elapsed_s": elapsed, "error": error, "result": summary}
    (run_dir / "summary.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    # copy proxy requests for this run
    if proxy_log.exists():
        (run_dir / "model_requests.jsonl").write_text(proxy_log.read_text(encoding="utf-8"), encoding="utf-8")
    print("SUMMARY", json.dumps(payload, ensure_ascii=False, default=str)[:3000])
    return payload
