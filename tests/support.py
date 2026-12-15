"""Shared browser/process helpers for tests."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from webhands.browser import BrowserDriver
from webhands.llm import OpenAICompatibleClient
from webhands.loop import RunResult, run_agent_loop
from webhands.models import TaskSpec
from webhands.policy import SecretStore
from webhands.trace import TraceWriter


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def chromium_executable() -> str:
    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()
    try:
        path = pw.chromium.executable_path
    finally:
        pw.stop()
    if not Path(path).exists():
        raise RuntimeError(
            f"Playwright Chromium is missing at {path}. Run: python -m playwright install chromium"
        )
    return path


@dataclass
class ChromeInstance:
    port: int
    cdp_url: str
    process: subprocess.Popen
    profile_dir: Path

    def open_tab(self, url: str, wait: bool = True) -> str:
        encoded = urllib.parse.quote(url, safe="")
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/json/new?{encoded}", method="PUT"
        )
        data = json.loads(urllib.request.urlopen(request, timeout=10).read())
        tab_id = data["id"]
        if wait:
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                for tab in self.tabs():
                    if tab.get("id") == tab_id and tab.get("title"):
                        return tab_id
                time.sleep(0.05)
        return tab_id

    def tabs(self) -> list[dict]:
        try:
            data = json.loads(
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=5).read()
            )
        except Exception:
            return []
        return [tab for tab in data if tab.get("type") == "page"]


@contextmanager
def launch_chrome(tmp_path: Path, executable: str | None = None):
    exe = executable or chromium_executable()
    port = free_port()
    profile = tmp_path / "chrome-profile"
    profile.mkdir(parents=True, exist_ok=True)
    args = [
        exe,
        "--headless=new",
        f"--remote-debugging-port={port}",
        "--remote-debugging-address=127.0.0.1",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--no-sandbox",
        "--disable-gpu",
        "about:blank",
    ]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1).read()
                break
            except Exception:
                if proc.poll() is not None:
                    raise RuntimeError("Chromium exited before opening CDP endpoint")
                time.sleep(0.15)
        else:
            raise RuntimeError("Timed out waiting for Chromium CDP endpoint")
        yield ChromeInstance(port=port, cdp_url=f"http://127.0.0.1:{port}", process=proc, profile_dir=profile)
    finally:
        try:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except Exception:
                proc.kill()
                proc.wait(timeout=5)
        except Exception:
            pass
        shutil.rmtree(profile, ignore_errors=True)


def run_engine(
    cdp_url: str,
    spec: TaskSpec,
    llm_base_url: str,
    out_dir: Path,
    secrets: SecretStore | None = None,
    model: str = "fake-model",
) -> RunResult:
    out_dir.mkdir(parents=True, exist_ok=True)
    secrets = secrets or SecretStore()
    trace = TraceWriter(out_dir / "trace.jsonl", secrets)
    driver = BrowserDriver(
        cdp_url,
        spec.allowed_url_prefixes,
        secrets=secrets,
        max_text=spec.limits.max_observation_chars,
    )
    try:
        driver.connect()
        driver.attach(target_url=spec.target_url, tab_id=spec.tab_id)
        llm = OpenAICompatibleClient(
            base_url=llm_base_url,
            model=model,
            timeout=min(spec.limits.request_timeout, 20.0),
        )
        return run_agent_loop(spec, llm, driver, trace)
    finally:
        driver.disconnect()
        trace.close()


def make_spec(**overrides) -> TaskSpec:
    data = {
        "name": "fixture-draft",
        "instruction": "Prepare the draft in the open editor tab without publishing.",
        "target_url": "http://127.0.0.1:1/editor.html",
        "allowed_url_prefixes": ["http://127.0.0.1:1/editor.html"],
        "verify": [{"kind": "element_exists", "selector": "#article-title"}],
        "limits": {"max_steps": 10, "max_seconds": 60},
    }
    data.update(overrides)
    return TaskSpec.from_dict(data)
