# cover-letter-agent

A LangGraph workflow that drafts a cover letter for a BA job ad from my own facts, checks the draft in code, pauses for my review, and exports the letter only after I approve. A FastAPI layer follows in this repo; the Nuxt frontend is a separate repo.

Status: setup only. No part of the workflow is built yet.

## Commands
- `uv sync`: install the project and the dev tools
- `uv run ruff check`: lint
- `uv run ruff format`: format (CI runs it with `--check`)
- `uv run mypy src tests`: type check
- `uv run pytest -q --cov=cover_letter_agent --cov-branch --cov-fail-under=100`: tests with the coverage gate

## Workflow rules
- Propose a plan before editing files. Wait for my approval.
- After every change run `ruff check`, `ruff format`, `mypy` and `pytest` with the coverage gate. All must pass.
- Never commit, push or open PRs. Leave changes uncommitted and suggest one commit message per logical change.
- Never put Claude session links in commit messages or PR descriptions.
- Do not add dependencies without asking.
- Type hints on every function (mypy strict). No `Any` without a comment explaining why.
- Edit files with the edit tool, never with shell scripts.
- Every loop and retry is bounded (`for ... in range`).
- Every HTTP call has an explicit timeout.

## Pinned on purpose
- Python 3.14: everything is tested on 3.14, while uv 0.13 defaults to 3.15. Moving to 3.15 is a change of its own.
- jobsuche-client and job-match-agent are pinned at tag `v0.1.0` via `[tool.uv.sources]`. Add them with `uv add "git+URL" --tag v0.1.0`, never with `@v0.1.0` in the URL: that fails with "conflicting URLs for package jobsuche-client", because job-match-agent pins it with `tag = "v0.1.0"`.
- job-match-agent v0.1.0 ships no `py.typed`, so a mypy override sets `follow_untyped_imports` for it: mypy still checks its code. Drop the override once a tag with `py.typed` is pinned.
- langgraph 1.x (`>=1.3,<2`) and langgraph-checkpoint-sqlite 3.x (`>=3.2,<4`): checked on Python 3.14 with langgraph 1.3.6. LangGraph's PyPI page lists Python only up to 3.13; `tests/test_smoke.py` shows that it runs on 3.14. Call `ainvoke(..., version="v2")`: it returns a typed object with `.value` and `.interrupts`. Type the config as `RunnableConfig`, or mypy strict rejects the call.
- Change none of these without asking.

## LangGraph
- A step that calls `interrupt()` runs again from its top on resume. So no model call, file write or other side effect above `interrupt()` in the same step.
- Resuming a run that is not paused raises no error: an unknown run starts from the top, and a finished run ignores the answer. Before a resume, check that `(await graph.aget_state(config)).interrupts` is not empty.

## Privacy
- Never put a real CV, profile, letter or contact details into the repo.
- Never open my real profile, facts file, contact details or saved runs.
- Tests use fictional data only.
- Never turn on LangSmith tracing (`LANGSMITH_TRACING`, `LANGCHAIN_TRACING_V2`): it would send every run, letters included, to LangSmith.
- Saved runs are SQLite files that hold letters. `.gitignore` keeps them out of git with `*.db*`, which also covers `runs.db-wal` and `runs.db-shm`.

## Layout
- `src/cover_letter_agent/`: the package, so far only a docstring and `py.typed`
- `tests/conftest.py`: the `anyio_backend` fixture (asyncio)
- `tests/test_smoke.py`: the imports, and a LangGraph run that pauses and resumes from a saved file
- `.github/workflows/ci.yml`: one job, `checks`, on every push and pull request
