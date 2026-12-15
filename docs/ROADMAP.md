# Roadmap

Public technical roadmap for WebHands. Priorities come from reproducible
browser experiments in [`experiments/stage0/`](experiments/stage0/REPORT.md).

## v0.1 — MVP 0: restricted browser operator (current)

- [x] Playwright-over-CDP driver attaching to an existing browser, pinned to one
      explicitly selected tab (URL prefix or tab id); disconnect leaves browser running.
- [x] Restricted tool API: `read_page`, `click`, `fill`, `type_secret`, `wait`,
      `press_key`, `finish`, `report_login_required` — no arbitrary code/network/cookies.
- [x] URL prefix policy with normalization; route-level navigation guard and
      popup blocking; other tabs untouched.
- [x] Forbidden-action gate (`APPROVAL_REQUIRED`) for publish/delete/pay and
      account/security actions.
- [x] Local secret store with origin scoping; password values redacted from
      snapshots, traces and tool results.
- [x] Loop control: max steps/time/request budget, repeated-action detection,
      context compaction.
- [x] Independent page verification before `VERIFIED`; JSONL trace and
      `result.json` evidence.
- [x] CLI (`tabs`, `run`), local fixture demo, unit/functional/security tests,
      privacy scanner, CI on Linux/Windows/macOS.
- [x] Cleaned, reproducible Stage 0 experiments and decision log.

## v0.2 — reliability and local-model quality

- [ ] Real authorized-tab pilot procedure with a dedicated profile, manual
      login by the owner, human approval before any external side effect, and
      fake-data security tests completed.
- [ ] Local model evaluation harness (scripted fixture tasks against local
      Ollama models; record steps, loops, success rate, token usage).
- [ ] Better page observation: optional accessibility tree / sectioned text,
      scroll action, visibility and iframe notes, element stability across
      re-renders.
- [ ] Richer verification: regex checks, network/response evidence hooks, and
      explicit "expected state vs actual state" evidence summary.
- [ ] Session handling: robust LOGIN_REQUIRED detection and owner handoff
      message; never attempt automatic login in this version.
- [ ] Optional local-only screenshot evidence (never sent to the model by
      default; opt-in per run).

## v0.3 — persistence and approvals

- [ ] Crash-safe task state/checkpoint integration (e.g. CrashFlow-compatible
      leases and idempotency keys) so interrupted runs can resume safely.
- [ ] Memory of verified scenarios: store stable selectors/steps for repetitive
      workflows and replay without an LLM call on every step.
- [x] Single-click approval flow: blocked click -> `approval_request.json`
      with whole-request fingerprint -> human `webhands approve` -> tamper and
      stale checks -> independent verification -> `approval_result.json`
      (replay refused).
- [ ] Multi-action approval queue/UI and durable resume of the whole agent loop.
- [ ] Multi-tab workspace policy: explicit allowlist of tab ids per task while
      keeping the same tool surface.
- [ ] Local OS credential vault integration (e.g. Windows Credential Manager /
      1Password) behind the same `type_secret` interface.

## Later / not in MVP

- Account registration flows only with explicit consent, legal/ToS checks and
  strong human handoff for CAPTCHA/SMS/identity.
- Scheduling/queue UI and multi-user permission model.
- Additional browser engines.

## Non-goals

- CAPTCHA solving or anti-bot bypassing.
- Running untrusted tasks directly in a personal browser profile.
- Storing secrets in the repository or letting the model read secret values.
