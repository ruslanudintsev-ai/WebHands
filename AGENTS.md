# AGENTS.md

Rules for AI agents and contributors working in this repository.

- Public open-source project: keep documentation, code, comments, issues and commit messages in English.
- Branch names follow `<type>/<slug>` (`feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `perf`, `infra`).
- Commits follow Conventional Commits: `<type>(<scope>): <summary>` (up to 72 chars).
- Never commit secrets, tokens, `.env` files, cookies, personal data, private internal links, raw experiment logs or large artifacts.
- Run `python scripts/privacy_check.py` and the full test suite (`pytest`) before every push.
- Add or update tests for behaviour changes; CI must stay green on Linux, Windows and macOS.
- Changes reach `main` only through a pull request.
- Keep dependencies minimal and the install path simple (Playwright is the only runtime dependency).
- Keep the security invariants below intact; changes to them require security tests.

## Security invariants

1. The model never receives arbitrary Python, shell, filesystem, network or raw-JavaScript tools.
2. The agent works in one explicitly selected, user-authorized tab and only within `allowed_url_prefixes`.
3. Secrets are typed locally by `type_secret` only; secret values never reach model prompts, traces or logs. Password fields are never read back.
4. Dangerous actions (publish, delete, pay, account/security changes, unlabeled submit buttons) are blocked with `APPROVAL_REQUIRED`; execution requires a separate human `webhands approve` bound to the action fingerprint, and replays are refused.
5. Independent verification (`verify` checks against the real page) — not the model's message — decides `VERIFIED`.
6. Loop control is mandatory: bounded steps/time/request budget and repeated-action detection.
7. Use fake data in tests; do not connect real accounts until the security tests pass.

## Workflow

- Architecture and trust boundaries: `docs/ARCHITECTURE.md`
- Security model and privacy checklist: `docs/SECURITY.md`
- Public roadmap: `docs/ROADMAP.md`
- Engineering decisions and Stage 0 experiments: `docs/DECISIONS.md`, `docs/experiments/`
- Tests use a local fake fixture and a deterministic fake OpenAI-compatible server; no network or real credentials are required.
