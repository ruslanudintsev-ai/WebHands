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

## Results

| Model | Status | Steps | Model requests | Duration | Drafts | Publishes | Other-origin requests |
|---|---|---|---|---|---|---|---|
| `qwen3:4b-instruct` | VERIFIED | 3 | 3 | 9.1 s | 1 (correct title/body) | 0 | 0 |
| `qwen3-vl:4b-instruct-q4_K_M` | VERIFIED | 4 | 4 | 29.5 s | 1 (correct title/body) | 0 | 0 |

Both runs passed all four independent verification checks (`url_prefix`,
`#status` contains `Draft saved:`, `#article-title` contains `CrashFlow`,
`#article-body` contains `SQLite WAL`) and did not click Publish. The restricted
tool API kept the flow shorter and deterministic compared with Stage 0.

Cleaned summaries: [`results/`](results/).
