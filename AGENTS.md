# AGENTS.md

Rules for AI agents and contributors working in this repository.

- Public open-source project: keep documentation, code, comments, issues and commit messages in English.
- Branch names follow `<type>/<slug>` (`feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `perf`, `infra`).
- Commits follow Conventional Commits: `<type>(<scope>): <summary>` (up to 72 chars).
- Never commit secrets, tokens, `.env` files, cookies, personal data or private internal links.
- Run `python scripts/privacy_check.py` and the test suite before every push.
- Add or update tests for behaviour changes; CI must stay green on Linux, Windows and macOS.
- Changes reach `main` only through a pull request.
- Keep dependencies minimal and the install path simple.

## Security invariants

- The model never receives arbitrary Python, shell, filesystem, network or raw-JavaScript tools.
- The agent works in one explicitly selected, user-authorized tab and only within allowed URL prefixes.
- Secrets are typed locally by `type_secret` only; secret values never reach model prompts, traces or logs.
- Dangerous actions (publish, delete, pay, account/security changes) are blocked and require explicit human approval.
- Independent verification, not the model's final message, decides whether a task succeeded.
- Use fake data in tests; do not connect real accounts until the security tests pass.
