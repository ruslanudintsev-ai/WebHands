# MVP 0 experiments (2026-12-15)

Reproducible end-to-end experiment for WebHands v0.1 against the local fake
fixture with a local Ollama model (no cloud calls, no real accounts).

## Run

Start Ollama, then:

```bash
python docs/experiments/mvp0/run_ollama_experiment.py \
  --model qwen3:4b-instruct \
  --summary-out docs/experiments/mvp0/results/qwen3-4b-instruct.json
```

The script starts the local fixture servers and an isolated headless Chromium,
opens the fixture editor tab, runs the WebHands loop with a task spec covering
Title/Body fill, Save draft, independent verification and no-publish policy, and
prints a cleaned summary. Raw traces stay local.

## Results and compatibility report

Generate a compact report from the cleaned summaries (no trace files are read):

```bash
python docs/experiments/mvp0/summarize_results.py
```

Pass result JSON paths to summarize other runs, or add `--out report.md` to save
the Markdown. Each row includes the exact model tag, success, missing tool calls,
request count and latency. `live_ollama_existing` means an existing historical
live Ollama result; it does not mean the current machine reran it. The runner
labels new runs `live_ollama`. Deterministic fake-server tests should be labeled
`scripted_fixture` and kept as separate rows; they do not measure model
compatibility or Ollama latency. `terminal_no_tool_call_failure` is `true` only for WebHands' exact terminal
`MODEL_ERROR` message, `model returned no tool calls` (after the bounded retry);
other model errors are `false`. Old summaries lacking this field render as
`unknown`. There is no historical failure row with sanitized, verified evidence
in this repository; the two retained results both passed.

## Previously recorded live Ollama results

| Model | Status | Steps | Model requests | Duration | Drafts | Publishes | Other-origin requests |
|---|---|---|---|---|---|---|---|
| `qwen3:4b-instruct` | VERIFIED | 3 | 3 | 9.1 s | 1 (correct title/body) | 0 | 0 |
| `qwen3-vl:4b-instruct-q4_K_M` | VERIFIED | 4 | 4 | 29.5 s | 1 (correct title/body) | 0 | 0 |

Both runs passed all four independent verification checks (`url_prefix`,
`#status` contains `Draft saved:`, `#article-title` contains `CrashFlow`,
`#article-body` contains `SQLite WAL`) and did not click Publish. The restricted
tool API kept the flow shorter and deterministic compared with Stage 0.

These previously recorded measurements are retained as `live_ollama_existing`
in [`results/`](results/). They were not rerun as part of this change.
