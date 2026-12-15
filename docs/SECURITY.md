# Security & privacy

## Scope

WebHands is a guard layer between an LLM and a user-authorized browser tab. It
reduces the damage a confused or prompt-injected model can do through the
provided tools; it is **not** a full OS sandbox or a substitute for browser
isolation.

## Trust boundaries

| Asset | Boundary / rule |
|---|---|
| Browser profile / sessions | Use a dedicated profile; WebHands never reads cookies, localStorage or storageState |
| Other tabs | Out of scope; only the pinned tab receives tools and a route guard |
| Secrets | External JSON file outside the repository; typed only by `type_secret`; origin-scoped; redacted from snapshots, traces and page-derived approval evidence |
| Page content | Untrusted data; navigation blocked outside `allowed_url_prefixes`; forbidden clicks blocked; password field values never returned |
| Model | Untrusted planner; arguments validated; tool surface restricted; `finish` does not imply success |
| Verification | Independent checks against the real page decide `VERIFIED` |
| Browser lifecycle | `playwright.stop()` disconnects only; WebHands never calls `browser.close()` on the user's browser |

## What WebHands guarantees (within the tool surface)

- No arbitrary JavaScript, Python, shell, filesystem or HTTP tool is exposed to the model.
- URL prefixes are normalized and checked for tab selection, document
  navigations (Playwright route guard) and tool actions.
- Popups opened by the pinned page are closed and recorded.
- Clicks matching built-in or task-configured destructive labels (publish,
  delete, pay, sign out, account/security, ...) stop with `APPROVAL_REQUIRED`.
  Execution requires a separate human `webhands approve` call bound to a full
  SHA-256 fingerprint over the whole request (action/target, page URL, element
  signature including value/href, reason, tab id, allowed URL prefixes, target
  URL and verify checks); tampered requests, stale URL/elements and replays are
  refused. The single-use `approval_execution.json` marker is claimed atomically
  only after validation, URL/element checks are repeated immediately before the
  click, and there is at most one click attempt. A failed or crashed attempt
  leaves the marker in place and is not retried in that run directory. Declared
  secrets in page-derived approval fields are redacted; pass the same secrets
  file to `approve` as to `run`.
- `press_key("Enter")` can submit only a focused GET form whose action/controls do
  not contain forbidden action labels; non-GET forms and forms with publish/
  delete/pay controls stop with `APPROVAL_REQUIRED`.
- `fill` refuses password/autocomplete-password fields; only `type_secret` can
  type a declared secret, and only on its configured origin.
- Password input values are rendered as `[redacted]` in snapshots.
- Loop control stops repeated identical calls, step/time/request budgets and
  model errors; success requires independent verification.
- Traces do not contain full page text or declared secret values; secret
  redaction also covers URL-encoded, JSON-escaped and base64 forms. Page-derived
  URL, element and reason fields in `approval_request.json`/approval results are
  redacted for declared secrets; do not put secret values in task specs or
  `verify` checks, and keep raw run directories local.

## What WebHands does **not** guarantee

- It is not an OS/container sandbox. The Python process runs with normal user
  privileges; use a separate profile and ideally a separate OS user/container
  for untrusted pages.
- Subresources loaded by an allowed page (scripts, images, fetch/XHR, iframes
  that are not document navigations) are not blocked by the navigation guard.
- The model still sees the visible text of the pinned tab; do not use cloud
  models for pages with sensitive content. Prefer a local Ollama model.
- Independent verification checks the declared selectors/URL/values; it is not
  a proof of semantic intent. Choose checks that represent real completion.
- Approval is at most one human-approved click attempt with URL/element binding
  and post-approval verification; it does not prove the action's broader
  semantic effect beyond those checks. The fingerprint is a local integrity
  binding, not a cryptographic signature or authentication of the approver —
  protect the run directory and verify the printed fingerprint yourself.
- MVP does not include account registration, password manager integration or
  automatic login flows; use only pre-authorized sessions.
- No CAPTCHA bypass, no stealth/proxy bypassing, no multi-tab operation.

## Secrets file format

Store it outside the repository (set `WEBHANDS_SECRETS_FILE` or
`--secrets-file`). Commit only examples with fake values.

```json
{
  "password": {
    "value": "replace-with-local-secret",
    "origin": "https://example.test"
  }
}
```

The value is loaded into the local Python process and typed directly into the
focused field. The model sees only the secret name.

## Privacy checklist before every push

1. Run `python scripts/privacy_check.py` and fix every finding.
2. Search the diff for personal paths, emails, private links, real tokens, cookies, page dumps and raw experiment logs.
3. Keep raw logs, screenshots and run artifacts out of git (`runs/`, `output/`, `*.log` are ignored).
4. Keep only cleaned, reproducible experiment scripts and summaries in `docs/experiments/`.
5. Use fake data in tests; do not connect real accounts until security tests pass.
6. Confirm `pytest` passes, including security tests for tab isolation, navigation blocking, approval gates, secret non-leakage and loop detection.

## Reporting

Open a private GitHub security advisory for this repository if available, or
open an issue without sensitive details and ask for a private channel. Do not
include real credentials or personal data in issues.
