# Architecture

## Design goals

1. **Work in the tab the user already authorized.** Attach over CDP to a
   dedicated browser profile and pin one existing tab by URL prefix or explicit
   tab id. Never touch other tabs or close the browser on exit.
2. **Give the model a small, safe tool surface.** No arbitrary Python,
   JavaScript, shell, filesystem or network tools. No cookie/storage access.
3. **Stop runaway loops.** Hard limits on steps, wall time and model requests,
   plus repeated-action detection and context compaction.
4. **Verify independently.** The model's `finish` message is a claim; page
   checks declare what must actually be true.
5. **Keep secrets local.** Secrets live in a local JSON store outside the
   repository and are typed by the tool layer only.
6. **Keep the code small.** Playwright (CDP) + Python standard library only.

## Components

```mermaid
flowchart LR
    U[Owner task JSON] --> CLI[webhands CLI]
    CLI --> P[Policy: URL prefixes, forbidden actions, secret scope]
    CLI --> D[BrowserDriver: Playwright over CDP, pinned tab]
    CLI --> L[Bounded agent loop]
    L --> M[OpenAI-compatible model client]
    L --> T[Restricted ToolExecutor]
    T --> D
    T --> P
    T --> S[Local SecretStore]
    T --> TR[JSONL trace]
    L --> V[Independent verifier]
    V --> D
    L --> R[result.json]
```

| Module | Responsibility |
|---|---|
| `browser.py` | Connect over CDP, list/select one tab, route-level navigation/popup guard, snapshot with refs, click/fill/wait/type_secret, verifier DOM reads, disconnect without closing the browser |
| `policy.py` | URL normalization and prefix checks, forbidden click gate, password-fill gate, secret store + origin scoping + redaction |
| `tools.py` | Eight-tool OpenAI schema, argument validation, dispatch, terminal outcomes |
| `loop.py` | Model loop, budgets, repeat detection, context compaction, final status, result object |
| `approval.py` | Approval request/fingerprint, stale URL/element checks, single-use approved click execution and post-approval verification |
| `verifier.py` | Independent DOM checks (`url_prefix`, `text_contains`, `value_contains`, `value_nonempty`, `element_exists`) |
| `llm.py` | Minimal OpenAI-compatible `/chat/completions` client using `urllib` |
| `trace.py` | Append-only JSONL events with secret redaction; never logs page text or secret values |
| `prompts.py` | System/user prompts; page text is explicitly marked untrusted data |
| `privacy.py` | Repository hygiene scanner (personal paths, private references, real-secret patterns) |

## Run flow

1. Load and validate the task JSON (at least one verification check is required).
2. Start a Playwright sync session and connect to `--cdp-url` (no browser launch,
   no `browser.close()` on exit — only `playwright.stop()` disconnects).
3. Select exactly one matching tab (`--tab-id` or unique `target_url` prefix).
   Refuse if missing, ambiguous, or outside `allowed_url_prefixes`.
4. Install a page route guard on the pinned page only: document navigation
   requests outside `allowed_url_prefixes` are aborted and recorded; popups are
   closed and recorded. Other tabs are untouched.
5. Read the initial observation (URL, title, visible text, interactive elements
   with per-element refs like `wh-1`; password values are shown as `[redacted]`).
6. Run the bounded loop:
   - budget checks (steps, seconds, model requests);
   - compact old tool observations if the history exceeds `max_history_chars`;
   - call the model with the fixed tool schema;
   - reject repeated identical tool calls at `max_consecutive_repeats`;
   - execute a tool, append its observation as a `tool` message.
7. On `finish`, run the independent verification checks against the current page.
   `VERIFIED` requires all checks to pass. Any other terminal (`APPROVAL_REQUIRED`,
   `POLICY_BLOCKED`, `LOOP_DETECTED`, `BUDGET_EXCEEDED`, `LOGIN_REQUIRED`,
   `MODEL_ERROR`, setup error) is never reported as success.
8. Write `trace.jsonl` and `result.json`, disconnect, exit `0` only for `VERIFIED`.

## Restricted tool API

| Tool | Arguments | Policy / safety |
|---|---|---|
| `read_page` | none | Only pinned tab; secret values redacted; password inputs `[redacted]`; visible text capped (default 6000 chars) and elements capped (40) |
| `click` | `target` (`wh-N`) | Ref from latest snapshot; forbidden click labels → `APPROVAL_REQUIRED`; navigation blocked if outside allowed prefixes |
| `fill` | `target`, `text` | Ref; password/autocomplete password fields rejected (`type_secret` only); text ≤ 5000 chars |
| `type_secret` | `name`, `target` | Secret must exist and its origin must match current page origin; value never returned/logged |
| `wait` | `seconds` | Clamped to 0–10 seconds |
| `press_key` | `key` | Allowlist Enter/Tab/Escape/ArrowUp/ArrowDown; Enter is allowed only in a focused GET form whose controls/action contain no forbidden action labels |
| `finish` | `summary` | Ends the loop; triggers independent verification |
| `report_login_required` | `reason` | Ends with `LOGIN_REQUIRED`; no further actions |

No tool exposes arbitrary JavaScript, raw CDP, HTTP requests, cookie/storage
reads, filesystem or shell access.

## Human approval flow

Forbidden clicks (`click` labels such as Publish/Delete/Pay) never execute
during a normal model run. Instead the loop stops with `APPROVAL_REQUIRED`,
stores `approval_request.json` (task verify checks, tab id, allowed URL
prefixes, target URL, exact action, page URL, element signature including
visible value and link href, reason and a full SHA-256 fingerprint over all of
those fields) and exits. Page-derived fields and the reason are redacted for
declared secrets. A human reviews the request and calls:

```bash
webhands approve --run-dir <out> --fingerprint <fp> --cdp-url <cdp>
```

Pass the same `--secrets-file` as the run if declared secrets were used, so
redacted stored fields and live values are compared consistently.
`approve_run()` recomputes and checks the request fingerprint, re-attaches to
the pinned tab, and verifies the URL and element signature are unchanged
(otherwise it stops with `POLICY_BLOCKED` without consuming the marker). Only
then does it atomically acquire the single-use `approval_execution.json`
marker, re-check the URL and element immediately before clicking, attempt the
approved click once without re-running the model, wait, run the independent
`verify` checks and write `approval_result.json`. The CLI writes
`approval_result.json` only for execution attempts; refusals leave an existing
result untouched. Tampered requests, stale targets and replays are
refused. Once claimed, a failed or crashed attempt leaves the marker in place
and is not retried in the same run directory. The model never sees or sets the
approval fingerprint. Non-click gates (for example Enter on a non-GET form)
still stop with `APPROVAL_REQUIRED` and do not produce a resumable request.

## State machine

- `FINISH` + all checks pass → `VERIFIED`
- `FINISH` + any check fails → `VERIFICATION_FAILED`
- Forbidden click → `APPROVAL_REQUIRED` (gated clicks write `approval_request.json`)
- Disallowed navigation/popup/secret origin/password fill → `POLICY_BLOCKED`
- Repeated identical call → `LOOP_DETECTED`
- Step/time/request budget → `BUDGET_EXCEEDED`
- Session expired report → `LOGIN_REQUIRED`
- Model endpoint/no tool calls → `MODEL_ERROR`
- Spec/CDP/tab/config → `SETUP_ERROR`

## Threat model

- **Page content is untrusted.** It may contain prompt injection. The tool layer
  does not depend on model obedience: navigation, click gates, fill rules and
  secret scoping are enforced outside the model. Page text is framed as data in
  the prompt, but the primary boundary is the restricted tool surface.
- **Model output is untrusted.** Tool arguments are validated; refs must exist;
  forbidden actions are gated; success is decided by the independent verifier.
  A human-approved click is executed only after fingerprint, URL and element
  checks pass.
- **Secrets stay local.** The model sees secret names only. Values are typed
  directly by Playwright, redacted from snapshots and traces, and scoped to an
  origin. Password field values are never included in snapshots. Declared
  secrets in page URLs/elements are also redacted from approval evidence.
- **Other tabs are out of scope.** Only the selected page object gets the route
  guard and tools; other pages are never navigated or closed.
- **Not a full OS sandbox.** The Python process itself has normal user
  privileges. For untrusted pages use a separate browser profile and ideally a
  separate OS user/container. Subresource requests (scripts/images/fetch) made
  by an allowed page are not blocked; only document/frame navigations are.
- **Evidence is redacted.** `trace.jsonl` logs tool names, args (truncated),
  event summaries, usage and statuses — never full page text or declared secret
  values. Approval request/result artifacts redact declared secrets in
  page-derived fields; do not put secret values in task specifications or
  `verify` checks, and keep raw run directories local.

## Stage 0 findings that shaped the design

The reproducible experiments in `docs/experiments/stage0/` tested Browser Use
1.0.12 with local Ollama models against a local fixture. Findings:

- Browser Use writes Python in a REPL; `allowed_domains` does not restrict
  Python networking, and its own docs call it a guard, not a sandbox.
- Local 4B models can complete a draft flow but may loop (93 steps observed) or
  claim success over an empty draft; the built-in judge produced both false
  positives and failures.
- Domain guards reset unrelated tabs to `about:blank` when attached via CDP.
- `type_secret` prevented a fake password from reaching model requests, while
  arbitrary Python could bypass navigation policy.

Therefore WebHands v0.1 uses Playwright over CDP directly with a restricted
tool API, hard budgets, a pinned tab, and independent verification instead of
reusing an unrestricted agent REPL. See `docs/DECISIONS.md`.
