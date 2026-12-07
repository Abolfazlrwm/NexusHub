## Summary

<!-- What does this PR change, and why? 1-3 sentences. -->

## Type of change

- [ ] `feat` — new feature
- [ ] `fix` — bug fix
- [ ] `security` — vulnerability fix or hardening
- [ ] `perf` — performance improvement
- [ ] `docs` — documentation only
- [ ] `refactor` / `style` — no behaviour change
- [ ] `test` — tests only
- [ ] `chore` / `ci` — tooling, deps, workflows

## Areas affected

- [ ] `engine` (packages/nexusagent)
- [ ] `api` (apps/api)
- [ ] `deploy` (Dockerfile, compose, release)
- [ ] `dashboard` (apps/dashboard)
- [ ] `rag` / `eval`
- [ ] repo-wide

## Checklist

- [ ] Tests added or updated for the behaviour change (coverage stays ≥ 90%)
- [ ] `make check-all` passes (ruff, mypy, pytest)
- [ ] Schema change? A migration is included (`make migration`)
- [ ] API change? `make openapi` was run and `docs-site/openapi.json` is updated
- [ ] User-visible change? `CHANGELOG.md` has an entry under *Unreleased*
- [ ] Docs / README / `.env.example` updated if behaviour or settings changed

## Notes for reviewers

<!-- Anything non-obvious, trade-offs taken, or areas you want feedback on. -->
