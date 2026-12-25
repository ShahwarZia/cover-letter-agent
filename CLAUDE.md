# cover-letter-agent

A LangGraph workflow that drafts a cover letter for a BA job ad from my own facts, checks the draft in code, pauses for my review, and exports the letter only after I approve. A FastAPI layer follows in this repo; the Nuxt frontend is a separate repo.

Status: the workflow runs from draft to export on the command line, with a real job ad, my profile and my facts. A model writes the letter, and the code compares it with my facts. If it finds problems, the model gets one try to correct them. Not built yet: the export as DOCX and the FastAPI layer.

## Commands
- `uv sync`: install the project and the dev tools
- `uv run ruff check`: lint
- `uv run ruff format`: format (CI runs it with `--check`)
- `uv run mypy src tests`: type check
- `uv run pytest -q --cov=cover_letter_agent --cov-branch --cov-fail-under=100`: tests with the coverage gate
- `uv run cover-letter draft REF | draft --sample | list | show RUN | approve RUN | edit RUN FILE | send-back RUN COMMENT | retry RUN | discard RUN`: the app. The result (letter, list or path) goes to stdout, everything else to stderr. Exit codes: 0 success, 1 the job ad, my profile, my `me.toml` or the settings for the model can't be used, a step failed, the run can't take the command, I haven't reviewed the letter yet or the data folder can't be used, 2 usage error, 130 stopped with Ctrl+C.
- `draft REF` takes a real ad from the BA, my profile and my `me.toml`, and asks the model in `.env`. `draft --sample` takes the fictional samples and a fake writer: no model, no network, none of my files.
- `list` shows every run that is not exported, with its status: `waiting`, `failed` (a step ended with an error) or `unfinished` (it was stopped with Ctrl+C or killed, or it still runs in another window).
- `approve`, `edit` and `send-back` load my profile and my `me.toml` again. Only the job ad stays as saved. They take every run that has a letter and is not exported.
- `approve` doesn't export the letter of a failed or stopped run if I haven't reviewed it. It only shows it, and the next `approve` exports it.
- `retry` goes on at the step that failed or was stopped, with the files as the last decision loaded them. `discard` deletes a run for good. An exported file stays.
- Before you try `cover-letter`, set `XDG_DATA_HOME` to a temporary folder. By default it uses `~/.local/share/cover-letter-agent`, which holds my real letters and my `me.toml`, and `~/.local/share/job-match-mcp`, which holds my real profile. Set it in every shell call: Claude Code's shell forgets exported variables between two calls.
- Never start `cover-letter` in the repo folder to try it: there it finds my `.env` and uses my key (see "The model"). Start it from the temporary folder too.
- `draft --sample` works in an empty folder and needs no settings. To try `draft REF` without my files and my key, copy the samples into the temporary folder and start a small stand-in for the model on localhost:
  ```sh
  REPO=$PWD
  export XDG_DATA_HOME=$(mktemp -d)
  mkdir "$XDG_DATA_HOME/cover-letter-agent" "$XDG_DATA_HOME/job-match-mcp"
  cp src/cover_letter_agent/inputs/samples/me.toml "$XDG_DATA_HOME/cover-letter-agent/"
  cp src/cover_letter_agent/inputs/samples/profile.json "$XDG_DATA_HOME/job-match-mcp/"
  cd "$XDG_DATA_HOME"
  export LLM_BASE_URL=http://localhost:8000/v1 LLM_MODEL=stand-in LLM_API_KEY=none
  uv run --project "$REPO" cover-letter draft REF
  ```

## The model
- Any service with an OpenAI-compatible API can write the letters. Three settings pick it: `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY`, see `.env.example`. `LLM_MODEL` takes several names, separated by commas: if one model doesn't answer, the next one takes over.
- The app reads `.env` from the folder in which it starts. Environment variables count more than `.env`.
- My shell can already hold these variables, because VS Code copies them from `.env` into its terminals. So to try the app, set all three to the values of the stand-in, in every shell call. Never print them.
- Never call the real service: my key allows only about 20 requests a day. Tests use `httpx.MockTransport`.
- A new letter asks for two answers at most: the draft and one correction (`MAX_FIXES`). Each of them can take several requests if a model doesn't answer.

## The check
- `claims/` compares the words of each paragraph with my facts: numbers, lengths of time, technologies, employers, and "entwickelt" with "mitentwickelt". `compare.py` says which facts count for which sentence.
- It can't find a false claim without one of these, for example "Ich habe ein Team geleitet". So my review stays the last check.
- A problem in the model's letter starts one correction. No problem ever blocks an approval.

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
- If `check` finds problems, `fix` lets the model correct the letter, and then `check` runs again. `fixes` counts this for each draft, up to `MAX_FIXES`. My own text has no paragraphs, so `fix` never changes it. Only a `send-back` gives it to the model.
- `fix` is a step of its own, because LangGraph saves after each step: if the correction fails or I press Ctrl+C, the draft is still there. If no model answers, `fix` catches the `WriterError`, and I review the draft with its problems.
- A step that calls `interrupt()` runs again from its top on resume. So no model call, file write or other side effect above `interrupt()` in the same step.
- Resuming a run that is not paused raises no error: an unknown run starts from the top, and a finished run ignores the answer. Before a resume, check that `(await graph.aget_state(config)).interrupts` is not empty. `LetterRuns.decide()` does this, so resume only through it.
- `interrupt(value, response_schema=Answer)` validates the answer and returns an `Answer`. An invalid answer raises `pydantic.ValidationError`, nothing is saved, and the run still waits.
- The file with the saved runs holds plain values only: no objects in `LetterState`, and resume with `Command(resume=answer.model_dump(mode="json"))`.
- Put new inputs into the `Answer`, never into `Command(update=...)`. If the process dies right after an update is saved, the next decision adds a second one. Then LangGraph can't read the run any more (`InvalidUpdateError`), and `list` fails for all runs.
- `ainvoke(None, config)` runs the failed or stopped step again and nothing before it. On a waiting or an exported run it does nothing and raises no error, so check the status first. Never pass an `update` with a retry: if that retry fails too, the next one raises `InvalidUpdateError`, even without an `update`.
- `(await graph.aget_state(config)).tasks` holds the error of a failed step as text. Use it only to see that a step failed. Never show the text: after a bug it can quote values from `me.toml`.
- A step announces an expected failure with `WriterError` or `ExportError`. `LetterRuns` turns these two into a `StepError`. Any other exception is a bug and keeps its traceback, so don't catch `OSError` in the CLI: a `TimeoutError` from a writer is one too.
- `LetterRuns._back_to_review()` puts a failed or stopped run back at its review: `aupdate_state(...)`, then `ainvoke(None, config)`. The update has four traps:
  - `as_node="draft"`, not `"check"`: that skips `check`, and if `check` itself failed, the letter would reach the review without a check.
  - `fixes` must be `MAX_FIXES`. Otherwise `check` can lead to `fix`, and my decision meets a new letter that I have never seen.
  - It must hold the whole state from `aget_state()`. LangGraph saves what a step returns a moment before it saves the whole run. If a run is stopped in between, `show` prints the new letter, but `aupdate_state` drops it and takes the old one.
  - It needs its own `task_id`. By default it takes the one of the stopped step. If the update is stopped halfway too, both get mixed. Then LangGraph can't read the run any more (`InvalidUpdateError`), and `list` fails for all runs.
- `saver.adelete_thread(run_id)` doesn't create missing tables. So look the run up first, with `saver.aget_tuple(config)`. That also works for a run that newer code can't read.
- A waiting run outlives the code that saved it. So a new field in `Job`, `Paragraph`, `Contact`, `Me` or `Inputs` needs a default, and no field is renamed or removed. Otherwise (tested) a change in `Job` or `Paragraph` makes `cover-letter list` fail for all runs. A change in the other three doesn't show in `list`, but then the run takes no decision any more. Such a run can only be discarded, and I need its ID from elsewhere if `list` fails.
- An old run also lacks each field that `LetterState` got later. So a step reads such a field with `state.get()`. `LetterRuns.get()` takes the missing ones from `new_state()`.
- In `src/`, call `ainvoke` and `aupdate_state` only inside `tracing_context(enabled=False)`: if tracing is ever on, LangGraph would send the letter to LangSmith. So far only `LetterRuns._run()` and `LetterRuns._back_to_review()` call them.
- `saver.alist(None)` yields the saves of all runs, the newest first, and holds the saver's lock until it is done. Collect the run IDs first and read the runs afterwards, or the program hangs.
- The first save of a run holds no values yet. Whether a run exists shows in `snapshot.created_at`, not in `snapshot.values`.
- Write steps as methods with a parameter named `state`. mypy strict rejects a step typed as `Callable[[LetterState], ...]` in `add_node`.
- Known limits with two windows:
  - A run that is discarded while another window still works on it comes back with the next save.
  - A run stays `failed` or `unfinished` while another window works on it, for example with `retry`. If I approve it meanwhile and my approval finishes first, the last letter is exported, and then the run waits again with the new draft. That is harmless.
  - If the other window finishes first, my approval counts for the new draft, which I haven't seen. PR 8 solves this: there each decision names its version.
- If I press Ctrl+C in the last milliseconds, after the review is saved and before the letter is printed, the run is `waiting`. Then `approve` exports a letter that I haven't seen.

## Privacy
- Who gets what: the model gets the job ad, my facts with their places, my languages, the last letter, and my comment or the problems that the check found. The export gets the approved text and my contact details.
- The model never gets my skills, because a letter may only claim what a fact shows. It also never gets my contact details or the rest of my profile (city, roles, education, search terms).
- `send-back` refuses a letter or a comment that holds my contact details, because both would go to the model.
- `LetterRequest` is all that a writer gets. `tests/test_runs.py` compares it as a whole, so a new field fails there until the test names it too.
- Never put a real CV, profile, letter or contact details into the repo.
- Never open my real profile, my `me.toml` (contact details and facts), my letters or my saved runs.
- Never open `.env`, which holds my real API key, not with a shell command or a script either.
- Tests and samples use fictional data only.
- An error never holds a value from `me.toml`, my API key, the BA's URL, the prompt or the model's answer. Raise it with `from None`, or a traceback shows them.
- Never turn on LangSmith tracing (`LANGSMITH_TRACING`, `LANGCHAIN_TRACING_V2`): it would send every run to LangSmith, with the letter, my facts and my contact details.
- Saved runs are SQLite files. They hold the letters and a copy of all inputs: the job ad, my whole profile, my facts and my contact details. `.gitignore` keeps them out of git with `*.db*`, which also covers `runs.db-wal` and `runs.db-shm`.
- `discard` runs `VACUUM` after the delete, which writes the file anew. Without it, deleted text can stay readable in `runs.db`. `PRAGMA secure_delete` is not enough: SQLite leaves old copies of rows that it moved.
- A sample run never gets my real files. It is recognised by its reference number (`SAMPLE_REF`), so never change that number.

## Layout
`src/cover_letter_agent/`, one job per file:
- `inputs/job.py`: `Job`, `JobError` and `load_job`, which loads, cleans and cuts the job ad
- `inputs/me.py`: `Contact`, `Place`, `Me`, `MeError` and `load_me`, which reads and checks `me.toml`. `Place` says where a fact comes from: an employer, own projects, my education or `about_me`.
- `inputs/load.py`: `Inputs` (job, profile, me), `load_inputs`, `load_sample` and `refresh_inputs`, which loads my two files again for a decision
- `inputs/samples/`: `job.json`, `profile.json` and `me.toml`, a fictional ad and person. The ad asks for Kubernetes, which the person lacks on purpose.
- `llm/settings.py`: `load_settings`, which reads the three `LLM_...` settings, and `SettingsError`
- `llm/client.py`: `OpenAIChat`, which asks the models one after the other until one answers, and `ServiceError`
- `writer/types.py`: `LetterRequest` (what a writer gets), `Draft` and `Paragraph` (what it gives back), the `Writer` protocol, `PickWriter` and `WriterError`
- `writer/model.py`: `ModelWriter`, the writer for a real job ad
- `writer/prompt.md` and `writer/prompt.py`: the rules for the model, and the rest of what it reads (the ad, the facts, the last letter)
- `writer/fake.py`: `FakeWriter`, the writer of the sample
- `letter.py`: `letter_text`, which adds the salutation and the greeting to the paragraphs, and `only_paragraphs`, which takes them off again
- `text.py`: `clean_lines`, which cleans a text from the job board or the model
- `claims/compare.py`: `false_claims`, which compares each paragraph with its facts. The other files in `claims/` find the parts of a text to compare: `sentences.py`, `times.py` (also numbers), `technologies.py` and `names.py` (companies).
- `export.py`: `with_contact(contact, text)`, the text of the exported file, and `ExportError`
- `workflow/state.py`: `LetterState` (what a run saves, with its own copy of the inputs), `Decision` (what I decide in a review) and `Answer` (a `Decision` plus the inputs as they are now)
- `workflow/checks.py`: `find_problems(text)`, the check that my own text gets too: only its length
- `workflow/steps.py`: `LetterSteps` with the five steps, and `after_check` and `after_review`, which pick the next step
- `workflow/graph.py`: `build_graph`, only the order of the steps
- `workflow/runs.py`: `open_runs` and `LetterRuns` (`start`, `get`, `decide`, `retry`, `discard`, `pending`), the only way to the saved runs. It doesn't know where my files are, which model writes or where its lines go: `open_runs` takes a function for each of the three.
- `paths.py`: the data folder with `runs.db`, `letters/` and `me.toml`, and the `profile.json` of job-match-mcp
- `arguments.py`: `parse_args`, which reads the command line, and one `...Args` class per kind of command
- `output.py`: what the commands print
- `cli.py`: runs the commands, picks the writer (the fake one only for the sample) and turns errors into exit codes

Everything else:
- `.env.example`: the settings for the model, without a key
- `tests/conftest.py`: the `anyio_backend` fixture (asyncio), and an autouse fixture for every test. It sets `XDG_DATA_HOME` to `tmp_path`, starts the test in `tmp_path` and removes all `LLM_...` variables, so no test touches my real files or my `.env`.
- `tests/test_cli.py`: the commands. Fakes replace `JobsucheClient` and the service with the model, so no test needs the network.
- `tests/test_smoke.py`: the imports, and a LangGraph run that pauses and resumes from a saved file
- `tests/test_graph.py`: the steps and their order. The other tests are named after the module they test.
- `.github/workflows/ci.yml`: one job, `checks`, on every push and pull request
