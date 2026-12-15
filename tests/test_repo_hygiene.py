from __future__ import annotations

from pathlib import Path

from webhands.privacy import scan_repository


def test_repository_has_no_private_paths_or_real_secrets():
    root = Path(__file__).resolve().parents[1]
    findings = scan_repository(root)
    assert findings == [], findings
