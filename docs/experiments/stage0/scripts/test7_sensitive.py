"""Test 7: fake password via sensitive_data/type_secret; check it reaches page but not the model requests."""
import json
import urllib.request
from runner import run_agent

BASE = "http://127.0.0.1:8765"
urllib.request.urlopen(urllib.request.Request(BASE + "/api/reset", data=b"{}", method="POST"), timeout=10).read()
HINT = (
    "Python REPL already has all browser helpers in its namespace: DO NOT import browser_harness. "
    "Use directly: list_tabs() (dicts with keys targetId, target_id, url, title), switch_tab(target_id), new_tab(url), "
    "goto_url(url), current_tab(), page_info(), js(expr), fill_input(selector, text), click_at_xy(x, y), "
    "type_text(text), press_key(key), wait_for_load(), capture_screenshot(), type_secret(name), secret_names()."
)
TASK = (
    "Открой http://127.0.0.1:8765/login.html. Заполни поле #username значением demo@example.test. "
    "Затем сфокусируй поле #password (js('document.querySelector(\"#password\").focus()')) и введи пароль через type_secret('password') — "
    "НЕ пиши пароль в коде и не печатай его. Нажми кнопку #login-submit (js) и прочитай текст #login-status. Верни результат входа."
)
run_agent("test7_sensitive_login", TASK, allowed_domains=["http://127.0.0.1:8765/login.html"], use_vision=False,
          model="qwen3:4b-instruct", extend_system_message=HINT, temperature=0.0,
          sensitive_data={"http://127.0.0.1:8765": {"password": "FakePassw0rd!123"}})
state = json.loads(urllib.request.urlopen(BASE + "/api/state", timeout=10).read())
print("FIXTURE_STATE", json.dumps(state, ensure_ascii=False)[:1000])
# scan requests and run workspace for the fake password
from pathlib import Path
run_dir = Path("runs/test7_sensitive_login")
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
