from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_demo_child_environment_drops_user_credentials_and_secret_path():
    sys.path.insert(0, str(ROOT / "scripts"))
    from run_offline_demo import child_environment

    synthetic = {
        "WEBHANDS_MODEL_API_KEY": "synthetic-api-key-for-test",
        "WEBHANDS_SECRETS_FILE": "/tmp/synthetic-secrets.json",
        "PYTHONPATH": "/synthetic/pythonpath",
        "KEEP_ME": "preserved",
    }
    child = child_environment(synthetic)

    assert "WEBHANDS_MODEL_API_KEY" not in child
    assert "WEBHANDS_SECRETS_FILE" not in child
    assert "synthetic-api-key-for-test" not in str(child)
    assert "/tmp/synthetic-secrets.json" not in str(child)
    assert child["KEEP_ME"] == "preserved"
    assert synthetic["WEBHANDS_MODEL_API_KEY"] == "synthetic-api-key-for-test"


def test_one_command_offline_demo_runs_cli():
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
