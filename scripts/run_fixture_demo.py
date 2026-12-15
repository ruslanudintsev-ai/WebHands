#!/usr/bin/env python3
"""Start the local fake fixture and an isolated headless browser for manual demos."""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from fixture_site import FixtureSite  # noqa: E402


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-port", type=int, default=8765)
    parser.add_argument("--other-port", type=int, default=8766)
    parser.add_argument("--cdp-port", type=int, default=9222)
    args = parser.parse_args()

    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()
    try:
        executable = pw.chromium.executable_path
    finally:
        pw.stop()
    if not Path(executable).exists():
        print("Playwright Chromium is missing. Run: python -m playwright install chromium", file=sys.stderr)
        return 2

    site = FixtureSite(app_port=args.app_port, other_port=args.other_port).start()
    profile = Path(tempfile.mkdtemp(prefix="webhands-demo-profile-"))
    browser = subprocess.Popen(
        [
            executable,
            "--headless=new",
            f"--remote-debugging-port={args.cdp_port}",
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--no-sandbox",
            "--disable-gpu",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    cdp_url = f"http://127.0.0.1:{args.cdp_port}"
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                urllib.request.urlopen(f"{cdp_url}/json/version", timeout=1).read()
                break
            except Exception:
                if browser.poll() is not None:
                    raise RuntimeError("Browser exited before CDP was ready")
                time.sleep(0.15)
        editor_url = f"{site.app_url}/editor.html"
        request = urllib.request.Request(
            f"{cdp_url}/json/new?{urllib.parse.quote(editor_url, safe='')}", method="PUT"
        )
        urllib.request.urlopen(request, timeout=10).read()
        print(json.dumps({"cdp_url": cdp_url, "editor_url": editor_url, "other_url": site.other_url}, indent=2))
        print("Fixture and browser are running. Press Ctrl+C to stop.")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        return 0
    finally:
        site.close()
        try:
            browser.terminate()
            browser.wait(timeout=5)
        except Exception:
            try:
                browser.kill()
            except Exception:
                pass
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
