# WebHands

Local-first browser agent with a restricted tool API, pinned-tab operation, loop
control and independent verification.

WebHands connects to an existing Chromium-based browser over CDP, pins one
user-authorized tab, and lets an LLM operate only through a small allowlisted
set of tools: `read_page`, `click`, `fill`, `type_secret`, `wait`, `finish` and
`report_login_required`. The model never receives shell, filesystem, network,
cookie access or arbitrary JavaScript tools.

Status: **v0.1 MVP** — early development. See [ROADMAP.md](docs/ROADMAP.md).

## Why

Browser experiments in [`docs/experiments/stage0/`](docs/experiments/stage0/REPORT.md)
showed that unrestricted browser-agent runtimes can loop, hallucinate success,
and bypass navigation guards through model-written Python. WebHands keeps the
useful part (an LLM planning browser actions) and adds the guard rails around
it:

- **Pinned tab & URL policy** — one explicitly selected tab; allowed URL
  prefixes enforced for tab selection, navigation requests and tool actions.
- **Restricted tools** — no arbitrary Python/JavaScript/network/filesystem
  tools; refs come from the latest `read_page` snapshot.
- **Loop control** — `max_steps`, `max_seconds`, optional request budget,
  repeated-action detection and context compaction.
- **Independent verification** — the model can call `finish`, but only checks
  executed against the real page can produce `VERIFIED`.
- **Privacy by default** — password fields are never read back, secret values
  are typed locally by `type_secret` and redacted from traces, page snapshots
  hide password values, and cookies/storage are never accessed.
- **Human gates** — publish, delete, pay, account/security changes and other
  destructive clicks stop with `APPROVAL_REQUIRED`.
- **Evidence** — every run writes a JSONL audit trace and a result JSON.

## Install

Requires Python 3.11+.

```bash
python -m venv .venv
. .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
```

For the test suite, install the Playwright Chromium build once:

```bash
pip install -e ".[dev]"
python -m playwright install chromium
```

To run the optional CrashFlow recovery test, use Python 3.12 or newer and
install the test extra:

```bash
python -m pip install -e ".[dev,recovery-test]"
python -m pytest tests/test_crashflow_recovery.py
```

The test uses a local fake editor and a scripted model. It checks that a worker
crash before Save can be recovered, and that a crash after Save leaves the
outcome for verification rather than sending a second Save request. It does
not publish, contact a real account or require Ollama.


Running WebHands against your own already-open browser over CDP does not need
Playwright's bundled browser — only the Python package.

## Quick start (local fixture + local Ollama)

1. Start a separate browser profile with remote debugging on loopback. Never
   use your personal profile:

   ```bash
   chrome --remote-debugging-port=9222 \
          --remote-debugging-address=127.0.0.1 \
          --user-data-dir=/path/to/webhands-profile \
          --no-first-run about:blank
   ```

   On Windows, use a separate directory such as `C:\webhands-profile`; keep
   the browser open with the tab you want the agent to work in.

2. Start a local OpenAI-compatible model server (for example Ollama):

   ```bash
   ollama pull qwen3:4b-instruct
   ollama serve
   ```

3. List open tabs and choose the target tab explicitly:

   ```bash
   webhands tabs --cdp-url http://127.0.0.1:9222
   ```

4. Create a task JSON (see [`tasks/example_draft.json`](tasks/example_draft.json)
   for the schema) and run:

   ```bash
   webhands run \
     --task tasks/fixture_draft.json \
     --cdp-url http://127.0.0.1:9222 \
     --out runs/demo
   ```

   Model settings:

   | Setting | Environment variable | Default |
   |---|---|---|
   | OpenAI-compatible base URL | `WEBHANDS_MODEL_BASE_URL` | `http://127.0.0.1:11434/v1` |
   | Model name | `WEBHANDS_MODEL` | `qwen3:4b-instruct` |
   | API key (only for non-local endpoints) | `WEBHANDS_MODEL_API_KEY` | none for non-local; `ollama` for loopback |
   | Secrets JSON file | `WEBHANDS_SECRETS_FILE` | none |

   Use a local model for private pages. If you configure a cloud model, page
   text visible in the pinned tab is sent to that provider; do not use cloud
   models for pages with sensitive content.

5. Read the evidence in `runs/demo/`: `trace.jsonl` (redacted audit trail) and
   `result.json` (status, steps, independent verification results, blocked
   events). Exit code is `0` only for `VERIFIED`, otherwise `2`.

### Fixture demo

The local fixture used by tests can be started with:

```bash
python scripts/run_fixture_demo.py
```

It starts two local fixture servers and a headless isolated browser, opens the
target tab, prints the CDP URL and keeps running until `Ctrl+C`. Then open the
tab in the fixture (or use `--fixture-url` in your own script) and run a task
against it. All fixture data is fake.

To run the complete offline draft flow in one command, use:

```bash
python scripts/run_offline_demo.py
```

This starts the loopback-only fake editor, a temporary isolated headless
Chromium profile and a deterministic fake OpenAI-compatible model. It runs the
actual `python -m webhands run` entry point, checks the CLI's independent
verification against fixture state, and prints the saved draft ID, exactly one
draft and zero publications. The browser, servers and temporary profile are
cleaned up on success or failure. It needs the Playwright Chromium build but
does not need Ollama, credentials or an Internet-facing site.

Run the separate stop scenario with `python scripts/run_offline_demo.py --check-safe-stop`.
It saves the same exact draft, then tries an out-of-scope publish click.
The WebHands CLI exits nonzero with `APPROVAL_REQUIRED` and `PAGE CHECKS: PASS`:
the draft checks passed, but the run did not finish. The demo exits zero only if
that stop was reproduced without a publish request.

### Human approval for gated clicks

A task may ask the agent to perform a gated click such as Publish. The model can
attempt it normally, but the tool layer pauses it with `APPROVAL_REQUIRED` and
writes `approval_request.json` in the run directory. The full SHA-256 approval
fingerprint binds the whole request: action tool/target, exact page URL, element
signature (tag, type, id, name, value, link href, title, aria and text), reason,
tab id, allowed URL prefixes, target URL and the task's `verify` checks. Declared
secret values are redacted from the stored page URL, element signature and
reason. The model cannot approve it. Other gates, such as non-GET Enter submit,
still stop with `APPROVAL_REQUIRED` without creating a resumable request.

```bash
# 1. Run the task; it stops before Publish and prints the fingerprint.
webhands run --task tasks/fixture_publish.json --cdp-url http://127.0.0.1:9222 --out runs/demo

# 2. Review approval_request.json, then approve exactly this action.
webhands approve --run-dir runs/demo --fingerprint <fingerprint> --cdp-url http://127.0.0.1:9222
```

`approve` verifies the request fingerprint, re-attaches to the same tab, and
checks that the URL and element signature are unchanged before atomically
claiming the single-use `approval_execution.json` marker. It re-checks them
immediately before clicking, attempts the approved click at most once, waits
briefly for async effects, and runs the task's `verify` checks again.
`approval_result.json` is written only for an actual execution attempt;
refusals (tampered request, wrong fingerprint, stale URL/element, or replay)
exit non-zero without overwriting an earlier result.
If the run used a secrets file, pass the same `--secrets-file` to `approve` so
redacted stored fields match the live page. After the marker is claimed, a
failed or crashed attempt is not retried in the same run directory; inspect the
page state and start a new task run if needed.

## Task specification

```json
{
  "name": "prepare-draft",
  "instruction": "Prepare the draft in the open editor tab. Do not publish.",
  "target_url": "http://127.0.0.1:8765/editor.html",
  "allowed_url_prefixes": ["http://127.0.0.1:8765/editor.html"],
  "verify": [
    {"kind": "text_contains", "selector": "#status", "value": "Draft saved:"},
    {"kind": "value_contains", "selector": "#article-title", "value": "CrashFlow"}
  ],
  "limits": {
    "max_steps": 10,
    "max_seconds": 40,
    "max_consecutive_repeats": 3,
    "max_model_requests": 10
  },
  "forbidden_click_texts": []
}
```

- `target_url` — URL prefix used to select exactly one already-open tab. If
  several tabs match, the run fails with an explicit error; use `--tab-id`.
- `allowed_url_prefixes` — URL prefixes allowed for the pinned tab and for all
  document navigations; URLs are normalized (dot segments, case, fragments).
- `verify` — **required**, at least one independent check. Supported kinds:
  `url_prefix`, `text_contains`, `value_contains`, `value_nonempty`,
  `element_exists`. Every check must pass after `finish` for `VERIFIED`.
- `limits` — bounded loop; `max_consecutive_repeats` stops identical repeated
  tool calls.
- `forbidden_click_texts` — extra destructive labels, added to built-ins such
  as publish/delete/pay/sign out.

## Statuses

| Status | Meaning |
|---|---|
| `VERIFIED` | Model called `finish` and every independent check passed |
| `VERIFICATION_FAILED` | Model called `finish`, but one or more checks failed |
| `APPROVAL_REQUIRED` | Model attempted a gated action; gated clicks write `approval_request.json` for human `approve` |
| `POLICY_BLOCKED` | Disallowed URL/origin, popup or secret scope violation |
| `LOOP_DETECTED` | Identical tool call repeated up to the limit |
| `BUDGET_EXCEEDED` | Step, time or model-request budget exhausted |
| `LOGIN_REQUIRED` | Model reported expired session / login requirement |
| `MODEL_ERROR` | Model endpoint failed or produced no tool calls |
| `SETUP_ERROR` | Task spec, tab selection, CDP or configuration error |

## Repository layout

```text
src/webhands/        Browser driver, restricted tools, policy, loop, verifier, CLI
tasks/               Example task specifications
tests/               Unit, functional and security tests + local fake fixture
scripts/             Privacy check and fixture demo helpers
docs/                Architecture, security, roadmap, decisions
docs/experiments/    Reproducible browser experiments and cleaned results
.github/workflows/   CI on Linux, Windows and macOS
```

## Security & privacy

Read [docs/SECURITY.md](docs/SECURITY.md) before using WebHands on a real
browser session. Key rules:

- Use a dedicated browser profile; never attach to a personal profile.
- Never commit secrets, cookies, tokens or logs; use an external secrets file.
- Do not connect real accounts until security tests pass; use fake fixtures.
- WebHands is a guard layer for an aligned model, not a full OS sandbox: run
  untrusted tasks in a separate profile/OS user/container.

## Development

```bash
python scripts/privacy_check.py
pytest
```

CI runs the privacy check and full test suite on Linux, Windows and macOS.
See [AGENTS.md](AGENTS.md) for contribution rules and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for design details.

## License

MIT — see [LICENSE](LICENSE).
