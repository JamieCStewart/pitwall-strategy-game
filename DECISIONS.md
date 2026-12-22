# Decisions

Notable technical decisions, newest last. Scope and targets live in `SPEC.md`.

## M0

- **`make check` is the single check command.** It wraps `uv run`, so only `uv` and `make` are needed.
- **mypy runs in strict mode on all Python**, not only `engine/` as the spec requires.
- **Later-milestone tooling is not installed yet.** `web/`, FastAPI and the modelling libraries arrive
  with the milestone that first uses them.
- **The engine boundary is an allow-list test**: standard library (minus network, process and
  database modules), `numpy`, and `f1game.engine` itself.
