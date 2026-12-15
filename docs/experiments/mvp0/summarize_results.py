#!/usr/bin/env python3
"""Summarize cleaned MVP0 experiment JSON files; never reads raw traces."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def summarize(paths: list[Path]) -> str:
    rows = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    lines = [
        "# MVP0 local model compatibility",
        "",
        "Generated from cleaned result JSON only. `live_ollama_existing` denotes a previously recorded live run; it is not a rerun. `scripted_fixture` denotes a deterministic fake-server run.",
        "",
        "| Source | Exact model tag | Success | Terminal no-tool-call failure | Requests | Latency (s) |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row.get('source', 'unspecified')} | `{row['model']}` | "
            f"{'yes' if row.get('success', row.get('status') == 'VERIFIED') else 'no'} | "
            f"{row.get('terminal_no_tool_call_failure', 'unknown')} | {row.get('model_requests', 'unknown')} | "
            f"{row.get('duration_s', 'unknown')} |"
        )
    lines += ["", "`true` means the run ended with WebHands' exact `MODEL_ERROR` message `model returned no tool calls` (after its bounded retry); other model errors are reported as `false`. Historical rows without this field remain `unknown`.", ""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="*", type=Path, default=[Path(__file__).parent / "results" / "qwen3-4b-instruct.json", Path(__file__).parent / "results" / "qwen3-vl-4b-instruct.json"])
    parser.add_argument("--out", type=Path, help="Optional Markdown output path")
    args = parser.parse_args()
    report = summarize(args.results)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
    else:
        print(report, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
