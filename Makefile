.PHONY: check race-test fix

check:  ## Run every check
	uv run ruff format --check .
	uv run ruff check .
	uv run mypy
	uv run pytest
	cd web && npm ci --silent && npm run check

race-test:  ## Play a full race in a real browser, on the server and in the hosted build
	cd web && npm run build && npx playwright test --trace off

fix:  ## Apply automatic formatting and lint fixes
	uv run ruff format .
	uv run ruff check --fix .
