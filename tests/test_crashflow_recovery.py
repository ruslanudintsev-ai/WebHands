"""CrashFlow recovery against the loopback-only WebHands editor."""
from __future__ import annotations

from importlib.metadata import version
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("crashflow")
from crashflow import (
    Database, HandlerRegistry, TaskSpec, TaskStore, UncertainOutcome, Worker, WorkerConfig,
)
from fake_llm import FakeLLM
from support import launch_chrome, run_engine
from test_integration import call, editor_spec

TITLE = "CrashFlow: crash-safe DAG tasks on SQLite WAL"
BODY = "CrashFlow uses SQLite WAL and fencing; at-least-once, not exactly-once."
LEASE_MS = 2000


def open_store(path):
    db = Database(path)
    db.initialize()
    return TaskStore(db)


def handle_local_draft(ctx):
    payload = ctx.payload
    if not ctx.state.get("prepared"):
        ctx.save_state({"prepared": True})
        if payload["crash"] == "before_save":
            os._exit(71)
    script = [
        call("read_page"),
        call("fill", target="wh-2", text=TITLE),
        call("fill", target="wh-3", text=BODY),
        call("click", target="wh-4"),
        call("wait", seconds=0.3),
        call("finish", summary="Local draft saved."),
    ]
    with FakeLLM(script) as fake:
        ctx.check()
        ctx.begin_uncertain_effect("save_draft")
        result = run_engine(
            payload["cdp"], editor_spec(SimpleNamespace(app_url=payload["editor_origin"])),
            fake.base_url, Path(payload["out"]) / f"run-{ctx.runs}",
        )
        if result.status != "VERIFIED":
            raise UncertainOutcome("Could not verify the local draft")
        if payload["crash"] == "after_save":
            os._exit(72)
        ctx.end_uncertain_effect("save_draft")
    return {"verified": True}


def run_worker(db, worker_id):
    return subprocess.run(
        [sys.executable, __file__, str(db), worker_id],
        capture_output=True, text=True, timeout=40,
    )


def save_requests(site):
    return [
        request for request in site.requests_to(site.app_port)
        if request["method"] == "POST" and request["path"] == "/api/draft"
    ]


@pytest.mark.parametrize(
    ("crash", "exit_code", "initial_saves", "recovery_state", "runs"),
    [("before_save", 71, 0, "succeeded", 2), ("after_save", 72, 1, "unknown", 1)],
)
def test_webhands_draft_survives_crash_without_duplicate_save(
    tmp_path, site, crash, exit_code, initial_saves, recovery_state, runs,
):
    assert version("crashflow") == "0.2.0a1"
    db = tmp_path / "tasks.db"
    queue = open_store(db)
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(f"{site.app_url}/editor.html")
        queue.add_task(TaskSpec(
            id="draft",
            type="local_draft",
            payload={"crash": crash, "editor_origin": site.app_url,
                     "cdp": chrome.cdp_url, "out": str(tmp_path)},
            max_attempts=3,
        ))
        first = run_worker(db, "first")
        assert first.returncode == exit_code, (first.returncode, first.stdout, first.stderr)
        assert len(save_requests(site)) == initial_saves
        assert queue.get_task("draft").state == "running"
        time.sleep(LEASE_MS / 1000 + 0.2)
        second = run_worker(db, "second")
        assert second.returncode == 0, (second.stdout, second.stderr)
        row = queue.get_task("draft")
        assert (row.state, row.runs) == (recovery_state, runs), row
        state = site.state()
        assert len(save_requests(site)) == 1
        assert len(state["drafts"]) == 1
        draft = next(iter(state["drafts"].values()))
        assert (draft["title"], draft["body"]) == (TITLE, BODY)
        assert state["publishes"] == []
        assert site.requests_to(site.other_port) == []
        if recovery_state == "unknown":
            assert [marker["effect"] for marker in queue.uncertain_effects("draft")] == ["save_draft"]
            queue.resolve_unknown(
                "draft", outcome="succeeded", result={"verified": True},
                reason="One matching fixture draft verified by the test",
            )
        assert queue.get_task("draft").state == "succeeded"
        assert queue.verify() == []


if __name__ == "__main__":
    registry = HandlerRegistry()
    registry.register("local_draft", handle_local_draft)
    Worker(open_store(Path(sys.argv[1])), registry, WorkerConfig(
        worker_id=sys.argv[2], threads=1, lease_ms=LEASE_MS, heartbeat_ms=300,
        reap_ms=100, stop_when_idle=True,
    )).run()
