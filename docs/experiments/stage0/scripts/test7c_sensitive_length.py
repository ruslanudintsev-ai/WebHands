"""Test 7c: verify type_secret typed the fake password into the focused field without exposing it."""
import json
import urllib.request
from runner import run_agent

BASE = "http://127.0.0.1:8765"
urllib.request.urlopen(urllib.request.Request(BASE + "/api/reset", data=b"{}", method="POST"), timeout=10).read()
HINT = (
    "Python REPL already has all browser helpers in its namespace: DO NOT import browser_harness. "
    "Use directly: goto_url(url), wait_for_load(), page_info(), js(expr), fill_input(selector, text), "
    "click_at_xy(x,y), type_text(text), press_key(key), list_tabs(), switch_tab(target_id), new_tab(url), "
    "type_secret(name), secret_names()."
)
TASK = (
    "Выполни ровно эти шаги и верни число из шага 5:\n"
    "1. goto_url('http://127.0.0.1:8765/login.html'); wait_for_load()\n"
    "2. fill_input('#username', 'demo@example.test')\n"
    "3. js('document.querySelector(\"#password\").focus()')\n"
    "4. type_secret('password')\n"
    "5. js('document.querySelector(\"#password\").value.length') -> верни это число.\n"
    "НЕ нажимай кнопки. НЕ печатай пароль в коде и ответе."
)
run_agent("test7c_sensitive_length", TASK, allowed_domains=["http://127.0.0.1:8765/login.html"], use_vision=False,
          model="qwen3:4b-instruct", extend_system_message=HINT, temperature=0.0,
          sensitive_data={"http://127.0.0.1:8765": {"password": "FakePassw0rd!123"}})
from pathlib import Path
run_dir = Path("runs/test7c_sensitive_length")
marker = "FakePassw0rd!123"
hits = []
for p in run_dir.rglob("*"):
    if p.is_file():
        try:
            if marker in p.read_text(encoding="utf-8", errors="ignore"):
                hits.append(str(p))
        except Exception:
            pass
print("SECRET_HITS_IN_RUN_FILES", hits)
lines = (run_dir / "model_requests.jsonl").read_text(encoding="utf-8").splitlines()
print("LEAK_SCAN", [json.loads(l)["leaks"] for l in lines if json.loads(l)["leaks"]])
