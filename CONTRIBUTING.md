# Contributing to NexusHub

Thanks for your interest in improving NexusHub. This document covers the
development setup, branch and commit conventions, and the pull-request
checklist.

## Prerequisites

- Python 3.10+ (3.12 recommended)
- `pip` ≥ 21
- Docker (optional) to build and run the gateway image
- (later milestones) Node.js 20+ for the dashboard

## Setup

```bash
git clone https://github.com/Abolfazlrwm/NexusHub.git
cd NexusHub
pip install -e "packages/nexusagent[dev]"        # engine only
# or, to also work on the API gateway:
pip install -e "packages/nexusagent[dev]" -e "apps/api[dev]"
```

Optional but nice: `pip install pre-commit && pre-commit install` runs ruff
and the whitespace hooks on every commit.

Run all checks locally before opening a PR:

```bash
make check        # engine: ruff + mypy + pytest
make check-all    # everything: engine + gateway
```

## Branch naming

- `feat/<area>-<short-description>` — features (e.g. `feat/engine-memory`)
- `fix/<area>-<short-description>` — bug fixes
- `docs/…`, `chore/…`, `refactor/…` — everything else

Areas: `engine`, `api`, `dashboard`, `rag`, `eval`, `infra`.

## Commit messages

This project follows [Conventional Commits](https://www.conventionalcommits.org/):

```text
<type>(<scope>): <imperative summary>

<optional body: motivation, trade-offs, what changed and why>
```

- Types: `feat`, `fix`, `security`, `perf`, `refactor`, `test`, `docs`, `style`, `chore`, `ci`
- Scopes: `engine`, `api`, `deploy`, `dashboard`, `rag`, `eval` — or none for repo-wide changes
- Keep commits small and self-contained: one logical change per commit

## Pull requests

- Target `main`; feature branches are merged with `--no-ff`
- Add or adjust tests for every behaviour change
- All CI checks must pass: ruff, mypy, pytest with coverage ≥ 90% (both
  packages, Python 3.10–3.13 and Windows), the PostgreSQL suite, the
  container smoke test and CodeQL
- API changes regenerate the committed schema with `make openapi`
- Update docs / README when behaviour or public APIs change; add a
  CHANGELOG entry under `Unreleased` for user-visible changes

## Database changes

The gateway schema is versioned with Alembic; migrations live in
`apps/api/src/nexushub_api/migrations/versions/` and ship in the wheel.

1. Change the SQLModel models in `apps/api/src/nexushub_api/models.py`.
2. Generate a migration against an up-to-date scratch database:
   `NEXUS_DATABASE_URL=sqlite:///./scratch.db make migration m="add foo"`.
3. Review it — keep it reversible, never drop user data without an
   explicit, documented upgrade path — and give it the next sequential id.
4. `tests/test_migrations.py` fails if the migrated schema and the models
   disagree, so a forgotten migration cannot reach `main`.

To run the gateway suite against PostgreSQL locally, point
`NEXUS_TEST_DATABASE_URL` at an empty database (CI does this on every push).

## Code style

- Formatting and lint rules are enforced by `ruff` (line length 100)
- Type annotations everywhere under `src/`; `mypy` must pass
- Docstrings for every public module, class and function
- The engine must never call `eval()`/`exec()` on model-controlled input —
  see the calculator tool for the safe AST-based pattern

## License

By contributing, you agree that your contributions are licensed under the
[MIT License](LICENSE).
