# The checks CI runs, in one place. Run `make check` before pushing.
# Install dependencies first with `uv sync` and `npm --prefix dashboard ci`.

export UV_LOCKED = 1

BENCHMARKS = uv run pytest secondshift/benchmarks -o python_files='bench_*.py'

.PHONY: check check-backend check-frontend check-api-types fix release

check: check-backend check-frontend check-api-types

check-backend:
	uv run ruff check --no-cache .
	uv run ruff format --check --no-cache .
	uv run pytest
	$(BENCHMARKS) --benchmark-disable

check-frontend:
	npm --prefix dashboard run lint
	npm --prefix dashboard run format:check
	npm --prefix dashboard run typecheck
	npm --prefix dashboard run test
	npm --prefix dashboard run build

check-api-types:
	npm --prefix dashboard run generate:api-types -- --check

# Rewrites files. Fixes what the linters can and formats everything.
fix:
	uv run ruff check --fix .
	uv run ruff format .
	npm --prefix dashboard run lint -- --fix
	npm --prefix dashboard run format

# Opens the pull request that releases VERSION. Merging it publishes the release.
# It updates uv.lock, which UV_LOCKED refuses.
release:
	env -u UV_LOCKED uv run --no-project python scripts/release.py $(VERSION)
