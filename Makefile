.PHONY: check fix

check:  ## Run every check
	uv run ruff format --check .
	uv run ruff check .
	uv run mypy
	uv run pytest
	cd web && npm ci --silent && npm run check

fix:  ## Apply automatic formatting and lint fixes
	uv run ruff format .
	uv run ruff check --fix .
