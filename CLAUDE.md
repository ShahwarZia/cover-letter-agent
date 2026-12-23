# cover-letter-agent

A LangGraph workflow that drafts a cover letter for a BA job ad from my own facts, checks the draft in code, pauses for my review, and exports the letter only after I approve. A FastAPI layer follows in this repo; the Nuxt frontend is a separate repo.

Status: the workflow runs from draft to export on the command line, but a fake writer returns a fixed letter. Not built yet: the real writer (model, ad, my facts), a retry for runs with a failed step, and the FastAPI layer.

## Commands
- `uv sync`: install the project and the dev tools
- `uv run ruff check`: lint
- `uv run ruff format`: format (CI runs it with `--check`)
- `uv run mypy src tests`: type check
- `uv run pytest -q --cov=cover_letter_agent --cov-branch --cov-fail-under=100`: tests with the coverage gate
- `uv run cover-letter draft | list | show RUN | approve RUN | edit RUN FILE | send-back RUN COMMENT`: the app. The result (letter, list or path) goes to stdout, everything else to stderr. Exit codes: 0 success, 1 the run can't take the command or the data folder can't be used, 2 usage error.
- Before you try `cover-letter`, set `XDG_DATA_HOME` to a temporary folder. By default it uses `~/.local/share/cover-letter-agent`, which holds my real letters.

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
- Only an approved review leads to `export`. An edit is not an approval: it goes back to `check` and `review`.
- A step that calls `interrupt()` runs again from its top on resume. So no model call, file write or other side effect above `interrupt()` in the same step.
- Resuming a run that is not paused raises no error: an unknown run starts from the top, and a finished run ignores the answer. Before a resume, check that `(await graph.aget_state(config)).interrupts` is not empty. `LetterRuns.decide()` does this, so resume only through it.
- `interrupt(value, response_schema=Decision)` validates the answer and returns a `Decision`. An invalid answer raises `pydantic.ValidationError`, nothing is saved, and the run still waits.
- The file with the saved runs holds plain values only: no objects in `LetterState`, and resume with `Command(resume=decision.model_dump())`.
- In `src/`, call `ainvoke` only inside `tracing_context(enabled=False)`: if tracing is ever on, LangGraph would send the letter to LangSmith. So far only `LetterRuns._run()` calls it.
- `saver.alist(None)` yields the saves of all runs, the newest first, and holds the saver's lock until it is done. Collect the run IDs first and read the runs afterwards, or the program hangs.
- The first save of a run holds no values yet. Whether a run exists shows in `snapshot.created_at`, not in `snapshot.values`.
- Write steps as methods with a parameter named `state`. mypy strict rejects a step typed as `Callable[[LetterState], ...]` in `add_node`.

## Privacy
- Never put a real CV, profile, letter or contact details into the repo.
- Never open my real profile, facts file, contact details or saved runs.
- Tests use fictional data only.
- Never turn on LangSmith tracing (`LANGSMITH_TRACING`, `LANGCHAIN_TRACING_V2`): it would send every run, letters included, to LangSmith.
- Saved runs are SQLite files that hold letters. `.gitignore` keeps them out of git with `*.db*`, which also covers `runs.db-wal` and `runs.db-shm`.

## Layout
`src/cover_letter_agent/`, one job per file:
- `writer.py`: the `Writer` protocol and `FakeWriter`
- `workflow/state.py`: `LetterState` (what a run saves) and `Decision` (the answer to a review)
- `workflow/checks.py`: `find_problems(text)`. The review shows the problems, they don't block.
- `workflow/steps.py`: `LetterSteps` with the four steps, and `after_review`
- `workflow/graph.py`: `build_graph`, only the order of the steps
- `workflow/runs.py`: `open_runs` and `LetterRuns` (`start`, `get`, `decide`, `waiting`), the only way to the saved runs
- `paths.py`: the data folder with `runs.db` and `letters/`
- `output.py`: what the commands print
- `cli.py`: the commands

Everything else:
- `tests/conftest.py`: the `anyio_backend` fixture (asyncio), and an autouse fixture that sets `XDG_DATA_HOME` to `tmp_path`, so no test touches my real letters
- `tests/test_smoke.py`: the imports, and a LangGraph run that pauses and resumes from a saved file
- `tests/test_graph.py`: the steps and their order. The other tests are named after the module they test.
- `.github/workflows/ci.yml`: one job, `checks`, on every push and pull request
