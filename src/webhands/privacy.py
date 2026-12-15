"""Repository hygiene scanner: rejects personal paths, private references and real secrets."""

from __future__ import annotations

import re
from pathlib import Path

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    "dist",
    "build",
    "runs",
    "output",
}

RULES: list[tuple[str, re.Pattern[str]]] = [
    ("windows_user_path", re.compile(r"[A-Za-z]:\\Users\\[^\\\s\"']+", re.IGNORECASE)),
    ("posix_home_path", re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+/")),
    ("temp_session_path", re.compile("AppData" + r"\\Local\\Temp", re.IGNORECASE)),
    ("private_hq_reference", re.compile("projects" + "-hq|" + "projects" + "_hq", re.IGNORECASE)),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("github_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
]


def scan_repository(root: str | Path) -> list[dict[str, object]]:
    base = Path(root).resolve()
    findings: list[dict[str, object]] = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            if path.stat().st_size > 2_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for line_no, line in enumerate(text.splitlines(), start=1):
            for rule_name, pattern in RULES:
                if pattern.search(line):
                    findings.append(
                        {
                            "file": str(path.relative_to(base)).replace("\\", "/"),
                            "line": line_no,
                            "rule": rule_name,
                        }
                    )
    return findings


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    findings = scan_repository(root)
    if findings:
        print("Privacy/hygiene check FAILED:")
        for item in findings:
            print(f"  {item['file']}:{item['line']} [{item['rule']}]")
        return 1
    print("Privacy/hygiene check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
