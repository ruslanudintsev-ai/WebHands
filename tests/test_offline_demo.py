from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_one_command_offline_demo_runs_cli_and_cleans_up():
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_offline_demo.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    evidence = json.loads(completed.stdout)
    assert evidence["status"] == "VERIFIED"
    assert evidence["verification_checks_passed"] == 4
    assert evidence["draft_count"] == 1
    assert evidence["publication_count"] == 0
    assert evidence["draft_id"] == "draft-1"
