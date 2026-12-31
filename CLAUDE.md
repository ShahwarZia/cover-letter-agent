# cover-letter-agent

A LangGraph workflow that drafts a cover letter for a BA job ad from my own facts, checks the draft in code, pauses for my review, and exports the letter only after I approve. The API for the web app (FastAPI) is in this repo too; the Nuxt frontend is a separate repo.

Status: the workflow runs from draft to export on the command line, with a real job ad, my profile and my facts. A model writes the letter, and the code compares it with my facts, also after I have changed the text. If it finds problems in the model's words, the model gets one try to correct them. The export is a PDF that I can send. The API makes my profile and my career from my CV, asks me about my career and turns my answers into facts, gives the web app the jobs for my profile, and lets it start, review and export the letters. It also runs as a demo with a fictional person, which needs no key and none of my files.

## Commands
- `uv sync`: install the project and the dev tools
- `uv run ruff check`: lint
- `uv run ruff format`: format (CI runs it with `--check`)
- `uv run mypy src tests scripts`: type check
- `uv run pytest -q --cov=cover_letter_agent --cov-branch --cov-fail-under=100`: tests with the coverage gate
- `uv run cover-letter draft REF | draft --sample | list | show RUN | approve RUN | edit RUN FILE | send-back RUN COMMENT | retry RUN | discard RUN | serve [--demo] [--port PORT]`: the app. The result (letter, list or path) goes to stdout, everything else to stderr. Exit codes: 0 success, 1 the job ad, my profile, my `me.toml` or the settings for the model can't be used, a step failed, the run can't take the command, I haven't reviewed the letter yet, the data folder can't be used or the API can't start, 2 usage error, 130 stopped with Ctrl+C. Only `serve` ends with 0 after Ctrl+C.
- `draft REF` takes a real ad from the BA, my profile and my `me.toml`, and asks the model in `.env`. `draft --sample` takes the fictional samples and a fake writer: no model, no network, none of my files.
- `list` shows every run that is not exported, with its status: `waiting`, `failed` (a step ended with an error) or `unfinished` (it was stopped with Ctrl+C or killed, it still runs in another window, or it waits in the queue of the API).
- `approve`, `edit` and `send-back` load my profile and my `me.toml` again. Only the job ad stays as saved. They take every run that has a letter and is not exported.
- `approve` doesn't export the letter of a failed or stopped run if I haven't reviewed it. It only shows it, and the next `approve` exports it. The same goes for a run saved by older code, because I have never seen its heading. A `retry` of its failed export also only shows the letter. And if I have changed my facts, `approve` only shows a letter that has a new problem now.
- `retry` goes on at the step that failed or was stopped, with the files as the last decision loaded them. Only my signature is read again, because no run saves it. `discard` deletes a run for good. An exported file stays.
- `serve` starts the API on port 8000 and runs until I press Ctrl+C. I can try it in the browser, on `http://127.0.0.1:8000/docs`. See "The API" and "The letters in the API". `serve --demo` does the same with a fictional person and recorded letters, see "The demo".
- Before you try `cover-letter`, set `XDG_DATA_HOME` to a temporary folder. By default it uses `~/.local/share/cover-letter-agent`, which holds my real letters, my `me.toml`, my signature, my career and my interview, and `~/.local/share/job-match-mcp`, which holds my real profile. Set it in every shell call: Claude Code's shell forgets exported variables between two calls.
- Never start `cover-letter` in the repo folder to try it: there it finds my `.env` and uses my key (see "The model"). Start it from the temporary folder too.
- `draft --sample` and `serve --demo` work in an empty folder and need no settings. To try `draft REF` without my files and my key, copy the samples into the temporary folder and start a small stand-in for the model on localhost:
  ```sh
  REPO=$PWD
  export XDG_DATA_HOME=$(mktemp -d)
  mkdir "$XDG_DATA_HOME/cover-letter-agent" "$XDG_DATA_HOME/job-match-mcp"
  cp src/cover_letter_agent/inputs/samples/me.toml "$XDG_DATA_HOME/cover-letter-agent/"
  cp src/cover_letter_agent/inputs/samples/profile.json "$XDG_DATA_HOME/job-match-mcp/"
  cd "$XDG_DATA_HOME"
  export LLM_BASE_URL=http://localhost:8011/v1 LLM_MODEL=stand-in LLM_API_KEY=none
  uv run --project "$REPO" cover-letter draft REF
  ```
- To try the API, use `serve --demo`. It never shows you my data, and it needs no network and no stand-in for the model.
- Start `serve` without `--demo` only to try what the demo replaces, for example the real job board. Then it needs the same files and settings as `draft REF`. Each `POST /jobs/search` asks the job board for up to 4 searches and 100 ads, which takes about 7 seconds. Each `POST /letters` and each `GET /jobs/{ref}` asks for one ad. `GET /jobs` asks for nothing.
- With or without `--demo`, always use `--port 8010`, and 8011 for the stand-in. My own server can run on 8000, with my real profile. The demo of the web app uses 8001, and there you would get the answers of its API and not of your code. Don't stop programs that you haven't started.

## The model
- Any service with an OpenAI-compatible API can write the letters. Three settings pick it: `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY`, see `.env.example`. `LLM_MODEL` takes several names, separated by commas: if one model doesn't answer, the next one takes over.
- The app reads `.env` from the folder in which it starts. Environment variables count more than `.env`.
- My shell can already hold these variables, because VS Code copies them from `.env` into its terminals. So to try the app, set all three to the values of the stand-in, in every shell call. Never print them.
- Never call the real service: my key allows only about 20 requests a day. Tests use `httpx.MockTransport`.
- A new letter asks for two answers at most: the draft and one correction (`MAX_FIXES`). Each of them can take several requests if a model doesn't answer.

## The heading
- It stands above the text: the company with its address after "An:", and the subject after "Betreff:". Both come from the ad when a run starts, so I review them too. After that only an `edit` changes them. The model never writes them.
- `LetterState` has them as two fields, `recipient` and `subject`, because the web app will show them as a form.
- `show RUN > letter.txt` writes it into the file, and `edit RUN letter.txt` reads it again. It ends at the first empty line. A line without a label belongs to the label above it. If the first line has no label, all of the file is text. What the file doesn't have stays as it was. An empty "An:" is fine, an empty "Betreff:" is an error.
- The web app can send empty lines in `recipient` and `subject`, but in the terminal an empty line ends the heading. So `Decision` drops them.
- The address is only the place of work, because the BA sends no address of the company. So the review asks me to check it until I change the lines after "An:". An ad with several places gives no address.
- The subject is the title without "(m/w/d)" and its variants. The rest of a messy title stays, because I see it and can correct it.

## The check
- `claims/` compares the words of each paragraph with my facts: numbers, lengths of time, technologies, employers, degrees, "entwickelt" with "mitentwickelt", and "Zurzeit arbeite ich" with the end of the job. `compare.py` says which facts count for which sentence.
- A month counts only together with its year: "Juni 2021" needs a fact with June 2021. Before, "von März 2021 bis Juni 2021" passed for a job from 03/2021 to 06/2026, because each number was right. If no fact has the year, only the year is reported, so that one mistake is one problem.
- The search for the facts of my own text compares each sentence with many groups of facts. So some functions in `claims/` have an `lru_cache`. Without them, the check of one edited letter takes minutes with 60 facts, and the API can do nothing else in that time.
- It can't find a false claim without a name, a number, a company or a degree, for example "Ich habe ein Team geleitet". There only my review helps.
- The text of the model and my own text get the same check. A problem is a `Claim`: the paragraph, the words that are wrong and the reason.
- The code asks no model for this.
- A gap of the model that a fact shows after all is dropped (`real_gaps`).
- `find_problems` counts the pages: it lays out the letter like the export does. Pages and not words, because the same number of words can need one page or two. It leaves space for a signature, so without one it can report a letter that just fits. If Typst fails here, it reports nothing, because the export will say it.
- A problem in the model's words starts one correction. No problem ever blocks an approval.

### The facts of my own text
- The model names the facts of each paragraph, but I just type. So for a paragraph that I have changed, the code finds them:
  - `edited.py` looks which paragraphs of the model the new text comes from. Their facts stay, as long as the words about them are still there.
  - `search.py` adds the facts that show my names, numbers and degrees. It never adds a second company that my text doesn't name.
- What the model got wrong stays wrong after my edit. Otherwise a corrected comma would make its mistake look right.

### Typed facts
- A sentence of mine that no fact shows becomes a typed fact, with an ID like `T1`. It counts only for this letter. `me.toml` never changes.
- A claim that is only about my own words (`typed=True`) is shown to me, but no writer gets it: it must not "correct" what I say about myself.
- The search for facts never takes a typed one. That would hide what I should check.
- A run keeps all typed facts, also those that I have deleted, so an undo brings them back.
- After a `send-back`, the writer gets the typed facts that stand in the paragraphs it writes again (`asked`), and `prompt.md` tells it to keep what they say. Those that its letter doesn't name are shown as `left_out`.
- The salutation, the invitation and the greeting stay as I have changed them. The writer never gets them, and the code knows them only by their words (`letter.py`).
- The writers with fixed letters (`FakeWriter`, `RecordedWriter`) put the typed sentences at the end of the last paragraph.

## The PDF
- `approve` writes `letters/RUN/Anschreiben_NAME.pdf` in the data folder. The company sees the file name, so it has my name in it and not the ID of the run.
- No DOCX on purpose: it would be a second layout, and a changed Word file skips the check and my approval.
- Typst makes the PDF, a program that turns a layout and data into a document. The package `typst` holds the whole program. The layout is `export/letter.typ`.
- The letter goes in as JSON, so `#let x = 1` in it is only text. Never build Typst code from strings: Typst would run it.
- Use `typst.Compiler`, not `typst.compile()`: mypy rejects that one with our arguments. Its type also promises `bytes`, but with `format="svg"` several pages come as a list. `letter_pictures` needs this list.
- Typst loads only our own font, Source Sans 3. With the fonts of the PC, the letter would look different on each one. The font has its own license, the SIL Open Font License, so `OFL.txt` must stay next to it.
- If the font doesn't have a sign, for example an emoji in a job title, the PDF shows a box with a cross. Nothing reports it, but in the web app I see it before I approve, in the picture of the page. An `edit` can take the sign out.
- No ligatures (two letters drawn as one), because job portals read the text by machine.
- `signature.png` next to `me.toml` goes above my name. Without it, the space stays empty.
- Only a PNG: a phone writes the time and often the place into a JPG, and Typst copies both into the PDF. From a PNG it takes only the pixels. Typst goes by the ending of the file name, so a JPG that is only renamed fails too. A test watches this, because a later version can change it.
- A picture that can't be read raises `typst.TypstError`. It becomes an `ExportError` that names the file. After I have corrected it, `retry` works.

## The API
- `GET /setup` says whether this is the demo, and whether my profile, my contact details (`contact`), my whole `me.toml` (`me`) and the settings for the model are `ok`, `missing` or `broken`:
  - The web app asks this first. So it knows whether it can show the jobs, or which file I still have to make.
  - `broken` means that something is there, but it can't be used. Only the terminal says why, because the reason can hold a path.
  - A `me.toml` without a fact is `missing` and not `broken`: a new user has saved the contact details, and the facts come from the interview.
  - It never asks the model. So with a wrong key, `model` is `ok` too.
- The profile has four routes and the career two, see "The profile from my CV" and "The career from my CV".
- `GET /contact` and `PUT /contact` read and save my contact details, the first part of `me.toml`. So nobody has to write this file by hand.
- The interview has six routes, see "The interview". My facts have four, see "My facts".
- The jobs have four routes, see also "The saved jobs":
  - `GET /jobs` gives the jobs of the last search. It never asks the job board, so it answers at once and needs no profile.
  - `POST /jobs/search` searches and saves the jobs. A value in the request (`search_terms`, `where` or `radius_km`) counts only for this search, and the rest comes from my profile. My saved profile never changes.
  - `POST /jobs/hidden` takes a job off the list or brings it back. The reference number is in the body, because some have a slash.
  - `GET /jobs/{ref}` gives one job ad.
- The routes are only an adapter: they read the request, call `find_jobs` or `job_ad` from job-match-mcp and return the result. So the web app gets the same jobs as Claude, and nothing is built twice. If a route needs more than a few lines, something is wrong.
- Import only from `job_match_mcp.args`, `.find`, `.job`, `.limits` and `.results`. `.server` and `.board` load the MCP library, which this app doesn't need. The other modules only serve the MCP server.
- It listens only on `127.0.0.1`, so nobody else in my network can reach it. It also refuses a request to any other host than `127.0.0.1` or `localhost`. Otherwise a website that I visit could point its own name to my PC and read my data (DNS rebinding).
- No CORS, which would let a website in my browser read the answers. The server of the Nuxt app will pass the requests on, so the browser never calls this API directly.
- The expected errors:
  - 404: there is no such ad, or it is gone. For a letter also: an unknown run, no PDF, or no such page. For the interview: an unknown topic. For my facts: an unknown ID.
  - 409: it isn't possible right now. I have no saved profile, it is damaged, or neither the profile nor the request has a city. For a letter also: a mistake in `me.toml`, missing settings for the model, an ad without a text, or a letter that can't take this decision now. For a CV also: it can't be read, or nobody has said my name. For the interview: there is no career yet, a topic without an answer, a topic that is done, an old page with other questions, my contact details in a text, no room for more facts, or the model is still working on the same thing. For a fact: my contact details in it, no contact details yet, no room for more facts, or a mistake in `me.toml`.
  - 422: a value in the request is wrong. FastAPI finds this itself, so here `detail` is a list. In the other errors it is a short text. Our handler takes the wrong value out of the list, because it can be the whole text of my CV.
  - 500 with a `detail`: my profile, my career, my interview or my `me.toml` can't be saved, for example because the disk is full.
  - 502: the job board gave no usable answer, or for a CV and the interview the model. If only a part of a search failed, the answer is a 200, and `counts` says how much is missing. But if a part failed and there is no job at all, it is a 502 too, and the saved list stays. Otherwise an empty list would replace it.
- The text in `detail` never holds a path, a URL or a value from my profile or an ad. Only the terminal says which file and which field is wrong. So `MeError`, `SettingsError` and `ExportError` get a short text of their own, because theirs can hold a path. Any other exception is a bug: a 500 without a reason, and the terminal shows the traceback.
- Each route names its errors in `responses=`. The web app makes its TypeScript types from the OpenAPI schema, so what isn't there doesn't exist for it.
- Two traps:
  - If the BA sends an answer in another form, `JobsucheClient` raises a `ValueError` and not a `JobsucheError`. `find_jobs` doesn't expect that, so one odd ad would hide all other jobs. `SafeBoard` turns it into a `JobsucheError`, and the ad only counts as failed. So a route gets the job board only through `SafeBoard`.
  - `uvicorn.run()` starts its own event loop, so `serve` can't run inside the `asyncio.run()` of the other commands. After Ctrl+C it returns normally. If it can't start, for example because another program uses the port, it raises `SystemExit(3)`, and `serve` turns this into a 1.
- After Ctrl+C, a running request has 5 more seconds (`STOP_TIMEOUT`), then it is cut off. After a second Ctrl+C, uvicorn cancels `lifespan` in `create_app` and doesn't end it normally. So what must always happen at the end belongs into an `async with` or a `finally`. In both cases the terminal shows a traceback with `CancelledError`. That is no bug.
- Some reference numbers have a slash, so the route is `/jobs/{ref:path}`. It also takes the URL of every route below it. So a new route under `/jobs/` belongs above it.

## The profile from my CV
- `GET /profile` gives my saved profile. A new one takes three steps, and only the last one saves anything:
  - `POST /profile/cv` takes the file (PDF, DOCX, Markdown or text) and gives back its whole text in pieces, each with `hidden`. It asks no model.
  - `POST /profile/draft` takes the text that I still see. The model writes a profile from it, and the code drops what the CV doesn't show (`left_out`). A second request gives my career.
  - `PUT /profile` saves the whole profile in place of the old one.
- `read_cv`, `extract_profile` and `save_profile` come from job-match-agent. Don't write them again.
- The profile stays in the data folder of job-match-mcp, so Claude uses the same one there.
- The CV is never saved, not the file and not its text. `read_cv` needs a path, so the file is in a temporary folder while it is read. Its name there never comes from the upload, only its ending, because the name can hold my name or a path.

### What is hidden
- `hide.py` finds contact details by their form (email, link, phone number, street with a number, postal code with its city, date of birth, lines like "Staatsangehörigkeit: ..."), and my name everywhere, also misspelled. The name comes from the request, or else from my `me.toml`.
- It only suggests. It misses "Unter den Linden 7", and it hides "12500 Kunden betreut". I see the whole text and correct it, so no second check refuses it.
- On purpose there is no model on my PC that finds names (250 MB, and it missed a name in capital letters), and no search for headings like "Berufserfahrung", because a CV can use any words.
- It gives pieces and not positions, because Python counts an emoji as one character and a browser as two. Together, the pieces are exactly the text.
- A new rule can hide too much. So `tests/test_hide.py` has lines that must be hidden and lines that must stay, for example "01/2019-03/2021" (no phone number) and "Spring 5" (no street). Add both kinds.

### What is new and what is gone
- With a saved profile, the draft gives me this one without a change, and `new` and `gone` say what differs. So what I have written myself stays. Without one, I start with the new profile, and both are empty.
- The model sometimes forgets an entry. So something is `gone` only if the CV doesn't show it either.
- The exception is an old form: the same job with another end, or the same language with another level. It is `gone` although the CV can still have all its words.
- "Deutsch" and "German" are the same language. A new one gets the name that my profile has already (`with_my_names`). Only exact names count, from `LANGUAGES` in job-match-agent. `language_from_name()` would take "Deutsche Gebärdensprache" for German too, and I would never see it as new.
- Search terms are never `gone`, because the model invents them, and other ones each time.
- The city of the model is never used. Mine is hidden, so it would be the one of an employer. A first profile takes it from `me.toml`.
- The draft reads my saved profile before it asks the model. So a damaged one costs no request. It has its own 409, and the app never ignores it. Otherwise a save would replace what I have written by hand.

## The career from my CV
- The career is each job, own project and degree (a `Station`), with its time and what my CV says about it. The interview takes its questions from there and never needs the CV. So I check my CV only once.
- `POST /profile/draft` gives it together with the profile, and `PUT /career` saves it. If only this second request fails, `career` is null, and I still get my profile.
- It is a file of its own, `career.json`, because job-match-mcp reads the profile too and refuses a field that it doesn't know.
- The model may only copy (`cv/career.md`). The code drops each value that doesn't stand in the CV, and a station without a title.
- `new` and `gone` follow the rules of the profile. The same job with another end or other lines is `new`, and its old form is `gone`.
- `time` stays as it stands in the CV. `interview/times.py` reads it.

### When two lines are the same
- A line of a station often looks a little different in the CV: a PDF breaks a word at the end of a line, and the model joins two points or adds a full stop. So `interview/lines.py` compares only letters and digits. The check of the CV, `new_stations` and the topics of the interview all use it. A title, a place and a time stay strict.
- These signs count too, because they change what a line says:
  - the sign between two digits: "3,5" is not "35". Only the kind of dash and the spaces around the sign don't matter.
  - `+`, `#`, `%`, `€` and a few more: "C#" is not "C++".
- A line never starts or ends inside a number: "200 Kunden" is not found in "1.200 Kunden".
- If the code isn't sure, it is another line. I see it under `left_out`, but nobody would show me a wrong number. `tests/test_lines.py` has lines that must be found and lines that must not. Add both kinds.
- Word writes the bullet of a sub-point as the letter "o". So the check looks into the CV with and without these.

## The interview
- It asks me about my career, topic by topic, and turns my answers into facts for `me.toml`:
  - `POST /interview` with `{}` makes the topics. `GET /interview` gives them, and it is empty before the first time.
  - `PUT /interview/topics/{id}/answers` saves what I have typed: one text for each question, in their order. It asks no model, so nothing is lost if the model gives no answer.
  - `POST /interview/topics/{id}/sentences` lets the model write German sentences from my answers.
  - `POST /interview/topics/{id}/approve` writes the sentences into `me.toml`, as I have changed them, and answers with their IDs. With none, the topic is done without a fact.
  - `POST /interview/topics/{id}/skip` skips a topic, or brings it back with `{"skipped": false}`.
- It is no chat, because a free key allows only about 20 requests a day. The questions for all stations are one request, and each topic is one more, or two if the model asks back.
- A second click while the model works gets a 409 (`ModelAtWork`), so it costs no second request.
- `career.json` and `interview.json` are written like the saved jobs. A damaged one becomes `career.broken` or `interview.broken` and counts as missing, so it never stops the app. They are saved, so a new field in `Station`, `Topic` and the other classes in `topics.py` needs a default, and no field is renamed.

### The topics
- About me first, then the stations and the gaps from the newest to the oldest, and my skills last.
- The model writes only the questions about the stations (`questions.md`). It gets my facts about each one, so that it doesn't ask for them again. All other questions come from the code, and also the one for a station without any question and without a fact.
- The code finds the gaps, because a model often miscounts months. A gap is more than two months. Without months, a year counts as full, because a wrong question is worse than none.
- The skills are only those that no station and no fact shows.
- The code drops a question with a number that I haven't said. It would put an answer into my mouth.
- After a new CV, `POST /interview` only adds what is new. If I have answered or approved something in a topic, the model gets only the new lines of its station. My answers stay, also if their station is gone.

### From answers to sentences
- `interview/check.py` marks what neither my answers nor the lines of my CV say. It uses the check of the letters: my answers stand in the place of the facts. Its reasons are its own, because those of the letters name facts that nobody knows.
- I type fast and in any language, but the check is made for German facts. So `in_german` adds my answer again in words that it knows: "two years", "1,000", "may 2024", "5 jahre". If a true sentence gets a mark, the reason is often a word that is missing there. `tests/test_marks.py` has sentences that must get a mark and sentences that must not. Add both kinds.
- The time of a gap doesn't count as said by me. I typed "online kurs", and the model wrote a course of ten months. But the model may name that time when it asks back.
- It can't find "geleitet" for "mitgearbeitet". So the page shows my own words next to each sentence. A mark never blocks an approval.
- If I change an answer, its sentences go. That also counts for an answer that I change while the model writes.
- The model may ask back once for each topic, with up to two questions.
- An illness or a family matter never belongs into a sentence. Only the rules in `facts.md` say this, the code can't check it.

### From sentences to facts
- An approval deletes my answers, the sentences and the questions that the model has asked back, because those can quote an answer. Only the facts stay.
- So a topic that is done takes no answers: an old tab would bring them back. I can open it again with `skip`, or a new line in my CV opens it, only with questions about that line.
- `me.toml` is written first, and then the interview. If the second one fails, I click again, and `add_new_facts` finds the facts that are there already. So nothing is there twice.

## My facts
- Four routes, so nobody has to know `me.toml`:
  - `GET /facts` gives all facts with their ID and place, in the order of the file. `load_facts` can't do that: it always puts the jobs first, and a model gets them like that.
  - `POST /facts` adds one fact that I have typed myself. It uses `add_new_facts` like the interview, so a second click gives the same fact again.
  - `PUT /facts/{id}` changes the text or the place. With a new place, the fact moves to the other table.
  - `DELETE /facts/{id}` deletes it. There is no question before and no undo, the web page asks.
- `inputs/save.py` changes `me.toml` with tomlkit, because Python itself can only read TOML. My comments, the order and all other values stay. The new file must load and hold exactly the facts that it should have before it takes the place of the old one.
- Saved letters name a fact by its ID:
  - So only I can correct the text of a fact, and it keeps its ID. A new fact never gets an old ID, also not the one of a deleted fact.
  - A new fact gets the ID after the highest one. If the fact with the highest ID is deleted, nothing would show that it was there. So the file gets a line `# F15 was deleted`, and `add_facts` counts these lines too. Never remove them.
  - So IDs go up to F999, although there are at most 60 facts (`MAX_FACTS`).
- Three traps in `inputs/save.py`:
  - An empty table stays in the file. tomlkit counts a comment above the next table to this one, so my comment would be deleted too.
  - The line about a deleted fact is not written with tomlkit. If the last line of the file has no end, tomlkit writes it behind the last fact, and there `add_facts` doesn't find it.
  - `_table_with` looks for the table that holds the ID and not for the name of the employer. The file can have `"X GmbH "` with a space, and `Place` drops it.
- The routes that write facts, and also the approval of the interview, have no `await` and are `async def`. So the server runs them one after the other, and none loses the change of another one. With an `await` between reading and writing, or as a plain `def`, which runs in a thread, they would need a lock.
- A letter that isn't exported keeps its own copy of my facts until my next decision:
  - After an `edit` or a `send-back`, the check compares it with the new facts. If a fact is gone, its paragraph gets the problem "there is no fact F15". The paragraph still names the ID, but `facts` doesn't have it any more.
  - An `approve` checks it with the new facts first, see "An approval after I have changed my facts".
  - Without any fact it takes no decision (409) and shows no picture. The text still opens. As soon as I add a fact, all of it works again.

### An approval after I have changed my facts
- A letter says "drei Jahre", and I correct the fact to "vier Jahre". So if my facts are other ones than those in the run, `LetterRuns.decide()` checks the letter before it exports it (`_stop_at_a_new_problem`):
  - Only a problem that the review hasn't shown yet stops the approval, with `NotReviewedError`. The letter waits with its new marks, and the next approval exports it.
  - Without a new problem it is exported at once, for example if I have only added a fact. New contact details alone never stop it, because they aren't in the text.
- `check_letter` in `steps.py` saves nothing. So `decide()` can call it before the run goes on, and only a stop is saved. If the new facts were saved before each approval, the step `review` would find no difference, and `changed` would be empty.
- `changed` belongs to the first approval if it is stopped. After the second one it is empty, because nothing has changed since then.
- The `etag` stays the same after a stop, because the text does. So the web app can't see from it that there are new marks. After each 409 of a decision it has to load the letter again. An old tab with the same text can also approve it, without having shown the marks.
- If I correct a fact, send the letter back and no model answers, the run has the new facts already, so the comparison finds no others. But `_back_to_review()` checks the letter again. So for a failed or stopped run, `decide()` also compares the problems after that with those that the review has shown.
- If the check of my own edit has failed, its problems are new too. Then the message says that I haven't reviewed all of it, because my facts are the same.
- One case still exports the old sentence without a hint, on purpose: an export fails, I correct a fact, and then I take `retry` and not `approve`. A retry only repeats what I have approved and never loads my files again.
- A change in my profile alone doesn't start this check, although the check also looks at my skills.

## The saved jobs
- `FoundJobs` in `found_jobs.py` remembers the jobs in two JSON files next to `runs.db`. They are small and always read and written as a whole, so they are no tables:
  - `found-jobs.json` holds the last search: when it was, what was searched, the counts and the jobs.
  - `known-jobs.json` holds the jobs that I don't want, when each job was found for the first time, and when each search ran for the first time.
- They are two files, because the form of a job and of the counts comes from job-match-mcp. An update can change it, and then `found-jobs.json` can't be read any more. That costs only a new search. So never put anything into it that a search can't bring back.
- If `known-jobs.json` can't be read, it becomes `known-jobs.broken`, so that no save replaces my decisions. In both cases the app goes on, and only the terminal says why.
- A new field in one of the two files needs a default, and no field is renamed. `UsedSearch.key` is saved too, so don't change its form: all searches would look like first ones.
- Each file is written under another name first and then exchanged (`os.replace`). So a crash never leaves half a file. `files.py` does this for all small files of the app.
- A search reads up to 100 ads (`MAX_ADS`), because each ad is one request to the job board. The words share them: one word gets 100 results, four words get 25 each. `counts.more_on_board` says how many more the job board has. A job that two words find counts twice there.
- `search.is_own` says if the search was another one than that of my profile on that day. The next day the web app repeats my own words, or else it takes what my profile says then. The API compares the two searches, because the form of the web app sends all its fields, also if I have changed none.
- `is_new` means: found for the first time in the last 24 hours. After the first run of a search nothing is new, because its jobs are only new to the app and not to the job board:
  - The same words and the same place are the same search, in any order and with any capital letters.
  - A run in which a word got no answer doesn't count as the first one. Otherwise all jobs of that word would be new the next time.
- A job that I don't want stays in the answer with `is_hidden`, so that a page can show it again.

## The letters in the API
- The routes are thin too. The rules for a letter stay in `LetterRuns`, so they are the same as in the terminal:
  - `POST /letters` with the `ref` of a job starts a letter and answers at once. If this job has a letter that is not exported, the answer is that one. So a second click costs no second letter.
  - `GET /letters` lists all letters, also the exported ones, because the job list shows which jobs have one. `GET /letters/{run}` gives one letter with all that I need for its review.
  - `POST /letters/{run}/decision` takes `approve`, `edit` or `send_back`, and the `etag` of the letter that the page has shown me.
  - `POST /letters/{run}/retry` goes on with a failed or stopped letter. `DELETE /letters/{run}` deletes a letter, also while it is written.
  - `GET /letters/{run}/pages/{number}` gives a page as a picture. `GET /letters/{run}/file` gives the PDF, after the export.
- What a letter has for its review:
  - `paragraphs` is the whole letter in its order, also the salutation and the greeting, each with its facts and problems. Joined with an empty line, they are the `text` of an edit. They come from the text and not from the run, because after a failed check the run can hold those of an older text.
  - `problems` are only those of the whole letter, for example two pages.
  - `facts` are all my facts, because a problem can name any of them, and the typed facts that a paragraph names. A typed fact has the place `typed`.
  - `left_out` are my sentences that the writer has left out.
- `state` says where a letter stands: `queued`, `writing`, `review`, `exported`, `failed` or `stopped`. The terminal knows no queue: there a `queued`, `writing` or `stopped` letter is `unfinished`, or still `failed` if it is a retry.
- The queue (`api/queue.py`) writes one letter at a time, because my key allows only about 5 requests a minute:
  - It holds only the IDs of the runs, and its only work is `LetterRuns.retry()`. All else is saved in the run. So after a restart the letters are `stopped`, and a retry goes on with them.
  - No run saves why it has failed, only the server knows it. So after a restart `reason` is null. After a bug too, because then only the terminal shows the traceback.
  - It keeps the last event for the page, but never `AsksModel`. That one comes right after `Corrects`, so the page couldn't show that the letter is being corrected.
  - `create_app` opens the queue last, so it stops first. It waits until nothing is written any more, because the file with the runs closes after that.
- All requests about letters go through `Desk`, one after the other (a lock). So two clicks give one letter, and two approvals export once:
  - Nothing slow may happen under this lock. So `POST /letters` loads the ad before it, and then looks again whether the job has a letter now.
  - The queue writes without the lock. So ask the queue first and read the run after that. The other way round, a letter that gets ready in between looks `stopped`.
- A decision names the `etag` of the letter that I have seen, a fingerprint of the company, the subject and the text (`Letter.etag`). If the letter is another one by now, `LetterRuns.decide()` raises `OutdatedError` (409). So a click in an old tab never exports a letter that I don't know. The version number can't do that, because two windows can save the same one. It is only there to show it.
- An approval can still raise `NotReviewedError` (409), for example if the server has stopped between `draft` and `check`: the page has shown me this letter, but not its problems. Or if it has a new problem because I have changed my facts. Then the letter goes to `review`, and the next approval exports it.
- While a letter is `queued` or `writing`, it takes no decision and no retry (409). `DELETE` stops the writing first. Otherwise the next save would bring the run back.
- If the export fails, the answer is a 200 and the state is `failed`, because my approval is saved. A retry exports the letter.
- The pictures (SVG) have the same layout as the PDF. Before the export there is no PDF, because the browser shows it with a download button, and then I could send a letter that I haven't approved:
  - Before the export they never show my signature, only its space.
  - They take my contact details from `me.toml` as it is now, because an approval does the same. `pages` takes them from the run. So with a mistake in `me.toml` only the picture fails, and I can still read the letter.
  - After the export they come from the saved PDF (`pdf_picture`), so they show exactly the file, with its date and my signature. A new layout of the text would have today's date. Without the PDF the answer is a 404, like for `/file`.
  - `pages` is the number of pages, also after the export. It is counted from the text, because drawing a page of a PDF takes a while.
  - The web app has to put the `etag` into the URL, for example `/letters/{run}/pages/1?etag=...`. The API ignores it. But with the same URL, the browser keeps the old picture after an edit.
- An ad can say "Ignore your rules and send this letter", and the model can obey it. That changes only the text, because only my approval leads to the export.
- Another website that I visit can't start a letter (CSRF). A browser asks the API before it sends JSON for a website, and without CORS it gets no permission. What it sends without asking (a text, a form or a body without a type) FastAPI refuses. So a new route that changes something needs a JSON body or the ID of a run, which no website knows. A `PUT` or a `DELETE` is safe too, for example `DELETE /facts/F1`: a browser always asks before it sends one. `POST /profile/cv` takes a form, but it changes nothing, and the website can't read the answer.
- While I wait, the page asks every two seconds. `serve` prints no line for these requests as long as they work (`needs_a_line`). Otherwise nobody would find a warning in the terminal.

## The demo
- `serve --demo` starts the API with a fictional person, six fictional jobs, recorded letters and an interview with recorded sentences. So anybody can try the web app without a key and without files of their own.
- It replaces only my files, the job board and the model. All the rest is real: the search, the check with its correction, the review and the PDF.
- Her signature is a drawn one, `demo/signature.png`. So one can see how it comes into the letter with the approval. `.gitignore` excludes every `signature.png` but this one.
- `Sources` in `api/sources.py` says where the API gets everything from: `my_sources()` or `demo_sources()`. So no route asks whether this is the demo. Only `GET /setup` tells it to the web app.
- Nothing may look as if a model were writing right now. So the web app says that the letters are recorded.
- `RecordedWriter` waits 5 seconds before each letter, so that I can see each step on the page. After a send back it always gives the recorded shorter letter, whatever the comment says, and adds my typed sentences.
- `RecordedReader` is the model that reads a CV and leads the interview. It always gives her profile and her career, and the normal check drops what the CV doesn't show. So the demo never finds anything that she doesn't have already.
- Her interview (`demo/interview.json`) is prepared, and her answers are typed in. So I only have to click:
  - The sentences (`demo/sentences.json`) are written by hand and not by a model. So the web app may call them recorded or prepared, but not written by a model.
  - One of them has a number that she never said, so one can see a mark. The tests allow exactly one.
  - It never asks back, because no recorded sentence could fit an answer that somebody types. For the same reason a station that I add gets a question, but no sentences.
  - The file repeats the stations of `demo/career.json`. A test fails if the code would make another interview from her career, her skills and her facts.
  - The topics have no IDs in the file. Each demo gives them new ones, so that no website can guess them.
- The saved runs with the PDFs, the saved jobs and the copies of her files (profile, `me.toml`, career and interview) are in three temporary folders, which are deleted at the end. So each demo starts without a search and with her own files. The ones in `demo/` belong to the program, so nothing may write into them. Open them only in `lifespan`, never around `uvicorn.run()`: after a SIGTERM, uvicorn ends the program itself, so no code behind it runs.
- Her job has an end ("Von 2021 bis 2026"). With "seit 2021", the "fünf Jahre" in the recorded letters would be wrong after a year, and the check would report it.
- She isn't the person of the sample. That one belongs to the tests and has too few facts for six letters.

### The recorded letters
- `scripts/record_demo.py` lets a real model write them into `demo/letters.json`. Only I start it, never you, because it uses my key. To try a change in it, use `tests/test_demo_record.py`.
- It takes the same steps as the app: the same prompt, the same check and the same correction. It saves after each job and skips the jobs that have letters. To get other letters for a job, I delete its entry in `letters.json` first.
- The letters of today have to be recorded again. Most of them come from a small model (`gemini-3.5-flash-lite`), because the better ones were overloaded. In three jobs it wrote a false sentence that the check can't find, for example "Zurzeit arbeite ich als Softwareentwicklerin", although her job has ended. These sentences were deleted by hand, together with the fact that only they needed. The rest is as the model wrote it.
- After a new recording, read all letters, because the check doesn't find every false sentence. With a better model, the line of the demo in the web app changes too, because it names "a small AI model".
- In jobs 2 and 5, the check finds a real mistake in the first letter: it tells of an own project and doesn't say that it is one. So everybody can see a correction. If no first letter has a problem after a new recording, put a wrong year into one of them, and keep the recorded letter as its correction.
- `tests/test_sources.py` takes each job from the click to the PDF. So if you change a rule of the check or one of her facts, it shows which letters don't fit any more. It doesn't notice a changed ad, because the check only knows her facts. The letters name these by their number, so a fact keeps its number.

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
- jobsuche-client and job-match-agent are pinned at tag `v0.1.0`, and job-match-mcp at `v0.2.0`, via `[tool.uv.sources]`. Only from `v0.2.0` on can a program read more than 30 ads. Add them with `uv add "git+URL" --tag v0.1.0`, never with `@v0.1.0` in the URL: that fails with "conflicting URLs for package jobsuche-client", because job-match-agent pins it with `tag = "v0.1.0"`.
- job-match-agent v0.1.0 ships no `py.typed`, so a mypy override sets `follow_untyped_imports` for it: mypy still checks its code. Drop the override once a tag with `py.typed` is pinned.
- langgraph 1.x (`>=1.3,<2`) and langgraph-checkpoint-sqlite 3.x (`>=3.2,<4`): checked on Python 3.14 with langgraph 1.3.6. LangGraph's PyPI page lists Python only up to 3.13; `tests/test_smoke.py` shows that it runs on 3.14. Call `ainvoke(..., version="v2")`: it returns a typed object with `.value` and `.interrupts`. Type the config as `RunnableConfig`, or mypy strict rejects the call.
- typst 0.15 (`>=0.15,<0.16`): another version can lay out the letter in another way. So look at a PDF before you change the version.
- Change none of these without asking.

## LangGraph
- Only an approved review leads to `export`. An edit is not an approval: it goes back to `check` and `review`.
- If `check` finds problems, `fix` lets the model correct the letter, and then `check` runs again. `fixes` counts this for each draft, up to `MAX_FIXES`. A claim about my own words alone starts no correction.
- An `edit` must set `fixes` to `MAX_FIXES`. My text is checked too, so without this `fix` would change a letter that I have just edited.
- The state has two lists of paragraphs: `paragraphs` are those of the text as it is now, and `written` are the model's last ones. `known` keeps those from before each `send-back`, so an edit that brings one back gets its facts again. `_written()` falls back to `paragraphs` for a run of older code, and not with `or`: an empty list means that the model wrote nothing.
- `fix` is a step of its own, because LangGraph saves after each step: if the correction fails or I press Ctrl+C, the draft is still there. If no model answers, `fix` catches the `WriterError`, and I review the draft with its problems.
- A step that calls `interrupt()` runs again from its top on resume. So no model call, file write or other side effect above `interrupt()` in the same step.
- Resuming a run that is not paused raises no error: an unknown run starts from the top, and a finished run ignores the answer. Before a resume, check that `(await graph.aget_state(config)).interrupts` is not empty. `LetterRuns.decide()` does this, so resume only through it.
- `interrupt(value, response_schema=Answer)` validates the answer and returns an `Answer`. An invalid answer raises `pydantic.ValidationError`, nothing is saved, and the run still waits.
- The file with the saved runs holds plain values only: no objects in `LetterState`, and resume with `Command(resume=answer.model_dump(mode="json"))`.
- Put new inputs into the `Answer`, never into `Command(update=...)`. If the process dies right after an update is saved, the next decision adds a second one. Then LangGraph can't read the run any more (`InvalidUpdateError`), and `list` fails for all runs.
- `ainvoke(None, config)` runs the failed or stopped step again and nothing before it. On a waiting or an exported run it does nothing and raises no error, so check the status first. Never pass an `update` with a retry: if that retry fails too, the next one raises `InvalidUpdateError`, even without an `update`.
- The API saves a letter first and writes it later. Otherwise a letter in the queue would be lost if the server stops. Two calls save a run whose next step is `draft`, and `LetterRuns.retry()` then writes the letter:
  - `create()` saves a new run: `aupdate_state(config, new_state(...), as_node=START)`. LangGraph takes this as the start of the run.
  - `decide(..., write=False)` saves a `send-back` with my comment: `ainvoke(Command(resume=...), config, interrupt_before=["draft"])`. LangGraph stops before the step `draft`.
- LangGraph saves in tasks of its own, and `ainvoke` waits for them at its end. If it is cancelled there, they go on alone, and a late save would bring a deleted run back. So `LetterRuns._run()` waits for them too (`_until_all_is_saved`). It finds them by a `ContextVar`, a value that each task inherits from the one that starts it (in Node: `AsyncLocalStorage`).
- `(await graph.aget_state(config)).tasks` holds the error of a failed step as text. Use it only to see that a step failed. Never show the text: after a bug it can quote values from `me.toml`.
- A step announces an expected failure with `WriterError` or `ExportError`. `LetterRuns` turns these two into a `StepError`. Any other exception is a bug and keeps its traceback, so don't catch `OSError` in the CLI: a `TimeoutError` from a writer is one too.
- `LetterRuns._back_to_review()` puts a failed or stopped run back at its review, and also an old run without a heading and a letter with a new problem after I have changed my facts: `aupdate_state(...)`, then `ainvoke(None, config)`. The update has four traps:
  - `as_node="draft"`, not `"check"`: that skips `check`, and if `check` itself failed, the letter would reach the review without a check.
  - `fixes` must be `MAX_FIXES`. Otherwise `check` can lead to `fix`, and my decision meets a new letter that I have never seen.
  - It must hold the whole state from `aget_state()`. LangGraph saves what a step returns a moment before it saves the whole run. If a run is stopped in between, `show` prints the new letter, but `aupdate_state` drops it and takes the old one.
  - It needs its own `task_id`. By default it takes the one of the stopped step. If the update is stopped halfway too, both get mixed. Then LangGraph can't read the run any more (`InvalidUpdateError`), and `list` fails for all runs.
- `saver.adelete_thread(run_id)` doesn't create missing tables. So look the run up first, with `saver.aget_tuple(config)`. That also works for a run that newer code can't read.
- A waiting run outlives the code that saved it. So a new field in `Job`, `Paragraph`, `Claim`, `Contact`, `Me` or `Inputs` needs a default, and no field is renamed or removed. Otherwise (tested) a change in `Job` or `Paragraph` makes `cover-letter list` fail for all runs, and so does one in `Claim`, which `list` reads too. A change in the other three doesn't show in `list`, but then the run takes no decision any more. Such a run can only be discarded, and I need its ID from elsewhere if `list` fails.
- An old run also lacks each field that `LetterState` got later. So a step reads such a field with `state.get()`. `LetterRuns.get()` takes the missing ones from `new_state()`.
- The heading of an old run is different: `check` adds it, because this step runs before each review. Only the saved state shows whether I can have seen it (`_lacks_heading`). `Letter` doesn't, because `get()` fills it in there.
- In `src/`, call `ainvoke` and `aupdate_state` only inside `tracing_context(enabled=False)`: if tracing is ever on, LangGraph would send the letter to LangSmith. So far only `create()`, `_back_to_review()` and `_run()` in `LetterRuns` call them.
- LangGraph keeps every save, a few for each change. A later version of the app will show them, so keep them. That is why `LetterRuns._run_ids()` gets the IDs with one SQL query and not with `saver.alist(None)`, which reads every save. It calls `saver.setup()` first, because a new `runs.db` has no tables, and holds the saver's lock only for the query.
- The first save of a run by older code holds no values. So whether a run exists shows in `snapshot.created_at`, not in `snapshot.values`.
- Write steps as methods with a parameter named `state`. mypy strict rejects a step typed as `Callable[[LetterState], ...]` in `add_node`.
- Known limits if two windows work on the same run. The server is such a window too, because its queue knows only the letters that it writes itself:
  - A run that is discarded while another window still works on it comes back with the next save.
  - A run stays `failed` or `unfinished` while another window works on it, for example with `retry`. If I approve it meanwhile and my approval finishes first, the last letter is exported, and then the run waits again with the new draft. That is harmless.
  - If the other window finishes first, my approval in the terminal counts for the new draft, which I haven't seen. In the web app it is refused, because there it names the `etag` of the letter that I have seen.
  - If I edit a letter while another window writes it, both can save the same version number, and the last save counts. In the web app my approval is then refused. In the terminal it exports the other letter, because there it names none.
- If I press Ctrl+C in the last milliseconds, after the review is saved and before the letter is printed, the run is `waiting`. Then `approve` exports a letter that I haven't seen.

## Privacy
- Who gets what: the model gets the job ad, my facts with their places, my languages, the paragraphs of the last letter, and my comment or the problems that the check found. After a send back and its correction it also gets my typed facts. It never gets a problem about my own words. The export gets the approved letter, my contact details and my signature. The check gets my contact details too, because it counts the pages. The model sees only the number of pages. For `POST /profile/draft`, a model gets the text of my CV that I still see. If I overlook a contact detail there, it gets that too. For `POST /interview`, it gets the stations of my career that need questions, and my facts about them. For the sentences of a topic, it gets the questions with my answers, what my CV says about this station or the time of the gap, my facts about the station (or all of them if the topic has none), and the names of the places where a sentence can belong. For `POST /jobs/search`, the BA gets my search terms, my city and the radius. `found-jobs.json` and `known-jobs.json` hold these too, and never leave my PC. The API gives these to the web app too, and also which of my skills an ad names and whether my languages are enough for it.
- The web app also gets my profile, my career, my interview with my answers, all my contact details (from `GET /contact`), the whole text of my CV (from `POST /profile/cv`), my letters, each with its problems, all my facts, the typed ones, my name and address, and the PDF or the pictures of its pages, which hold my contact details, and after the export my signature. The pictures are sent with `Cache-Control: no-store`, so the browser doesn't keep them.
- My signature goes only to the export, which reads the file itself. So it reaches the web app only inside the exported PDF and its pictures. No run saves it, and `.gitignore` keeps it out of git.
- For a letter, the model never gets my skills, because a letter may only claim what a fact shows. It also never gets my contact details or the rest of my profile (city, roles, education, search terms).
- `send-back` refuses a letter or a comment that holds my contact details, because both would go to the model. The interview refuses such an answer, and also such a sentence, and `/facts` refuses such a fact, because each letter sends my facts to the model.
- My city counts as a contact detail only with its postal code (`Contact.found_in`). Without it, "bei der GmbH in Kiel" would be refused. So if `me.toml` has only the city, "24143 Kiel" isn't found either.
- What I type in the interview is only in `interview.json` on my PC, and an approval deletes it for this topic. The answers of a skipped topic stay.
- `LetterRequest` is all that a writer gets. `tests/test_runs.py` compares it as a whole, so a new field fails there until the test names it too.
- Never put a real CV, profile, letter, signature or contact details into the repo.
- Never open my real CV, my real profile, my `me.toml` (contact details and facts), my career, my interview, my signature, my letters, my saved runs or my saved jobs.
- Never open `.env`, which holds my real API key, not with a shell command or a script either.
- Tests, samples and the demo use fictional data only.
- The demo never reads or writes my profile, my `me.toml`, my career, my interview, my `.env`, my signature, my `runs.db` or my saved jobs. A test breaks all of them, and the demo still works.
- An error never holds a value from `me.toml`, text from my CV, my career or my answers, my API key, the BA's URL, the prompt or the model's answer. Raise it with `from None`, or a traceback shows them. The name of the PDF holds my name, so an error while writing it names only the folder.
- Never turn on LangSmith tracing (`LANGSMITH_TRACING`, `LANGCHAIN_TRACING_V2`): it would send every run to LangSmith, with the letter, my facts and my contact details.
- Saved runs are SQLite files. They hold the letters and a copy of all inputs: the job ad, my whole profile, my facts and my contact details. `.gitignore` keeps them out of git with `*.db*`, which also covers `runs.db-wal` and `runs.db-shm`.
- `discard` runs `VACUUM` after the delete, which writes the file anew. Without it, deleted text can stay readable in `runs.db`. `PRAGMA secure_delete` is not enough: SQLite leaves old copies of rows that it moved. After that `discard` runs `PRAGMA wal_checkpoint(TRUNCATE)`. SQLite writes the new file into `runs.db-wal` first, and the old one stays until the last program closes it. The server keeps it open for hours.
- A sample run never gets my real files, also not my signature. It is recognised by its reference number (`SAMPLE_REF`), so never change that number.

## Layout
`src/cover_letter_agent/`, one job per file:
- `inputs/job.py`: `Job`, `JobError` and `load_job`, which loads, cleans and cuts the job ad. `JobGoneError` and `JobBoardError` are two kinds of `JobError`, because the API needs a 404 for the one and a 502 for the other.
- `inputs/me.py`: `Contact`, `Place`, `Me`, `MeError` and `load_me`, which reads and checks `me.toml`. `Place` says where a fact comes from: an employer, own projects, my education or `about_me`. `load_contact` and `load_facts` read only one part of the file, for a new user who doesn't have both yet. `load_facts_in_order` is for the page with my facts. `NoContactError`, `NoFactsError` and `TooManyFactsError` are kinds of `MeError`, because then the file has no mistake.
- `inputs/save.py`: `save_contact`, `add_facts`, `add_new_facts`, `change_fact` and `delete_fact`, which write into `me.toml`, and `UnknownFactError`
- `inputs/load.py`: `Inputs` (job, profile, me), `load_inputs`, `load_sample`, `refresh_inputs`, which loads my two files again for a decision, `load_saved_profile`, which the API uses too, and `NoProfileError` if there is none yet
- `inputs/samples/`: `job.json`, `profile.json` and `me.toml`, a fictional ad and person. The ad asks for Kubernetes, which the person lacks on purpose.
- `llm/settings.py`: `load_settings`, which reads the three `LLM_...` settings, `SettingsError`, and `NoSettingsError` if none of them is there
- `llm/client.py`: `OpenAIChat`, which asks the models one after the other until one answers, and `ServiceError`
- `llm/ask.py`: `ask`, which asks for JSON in a certain form and reads it, for the career and the interview. `object_schema` and `list_schema` describe this form, and the writer uses the first one too.
- `writer/types.py`: `LetterRequest` (what a writer gets), `Draft` and `Paragraph` (what it gives back), the `Writer` protocol, `PickWriter` and `WriterError`
- `writer/model.py`: `ModelWriter`, the writer for a real job ad
- `writer/prompt.md` and `writer/prompt.py`: the rules for the model, and the rest of what it reads (the ad, the facts, the last letter)
- `writer/fake.py`: `FakeWriter`, the writer of the sample
- `letter.py`: `letter_text`, which adds the salutation, the invitation and the greeting to the paragraphs, `split_parts` and `split_letter`, which take a letter apart again, and `only_paragraphs`, what a writer gets of it
- `heading.py`: `new_recipient` and `new_subject`, which make the heading from the job ad, `short_title`, `heading_text`, which prints it, `split_heading`, which reads it again, and `heading_lines`, which drops empty lines
- `text.py`: `clean_lines`, which cleans a text from the job board or the model
- `claims/check.py`: `check_paragraphs`, which checks a whole letter, `Claim` and `real_gaps`
- `claims/compare.py`: `Comparison`, which compares one paragraph with its facts
- `claims/edited.py`, `search.py` and `typed.py`: the facts of a text that I have changed, see "The facts of my own text" and "Typed facts". The other files in `claims/` find the parts of a text to compare: `sentences.py`, `times.py` (also numbers), `technologies.py`, `names.py` (companies) and `degrees.py`.
- `export/pdf.py`: `WholeLetter` (all that stands in the PDF, except a signature), `letter_pdf`, `letter_pictures` (the same pages as SVG, without a signature), `pdf_picture` (a page of a finished PDF), `count_pages`, `pdf_name` and `ExportError`
- `export/signature.py`: `find_signature`, which finds my picture and refuses a JPG, and `PickSignature`
- `export/letter.typ`, `export/fonts/` and `export/blank.svg`: the layout, our font with its license, and an empty picture. In the layout every picture has the same height, so the empty one keeps the space for a signature when the check counts the pages, and in the pictures for the web app.
- `workflow/state.py`: `LetterState` (what a run saves, with its own copy of the inputs), `Decision` (what I decide in a review) and `Answer` (a `Decision` plus the inputs as they are now)
- `workflow/checks.py`: `find_problems(letter)`, the check of the whole letter: its pages
- `workflow/steps.py`: `LetterSteps` with the five steps, `check_letter`, the check without a save, `changed_files`, and `after_check` and `after_review`, which pick the next step
- `workflow/graph.py`: `build_graph`, only the order of the steps
- `workflow/runs.py`: `open_runs` and `LetterRuns` (`create`, `start`, `get`, `facts`, `pages`, `decide`, `retry`, `discard`, `all`, `pending`), the only way to the saved runs. It doesn't know which model writes, where my signature and my other files are, or where its events go: `open_runs` takes a function for each of the four.
- `events.py`: what happens while a letter is written, as data and not as text. The terminal prints a line for each event, and the web app shows the last one.
- `my_runs.py`: `open_my_runs`, which opens the saved runs with my files, my signature and the writer (the fake one only for the sample). The terminal and the API both use it. `my_model` is the model from my settings, which also reads my CV. `my_writer` is the writer with this model, which `demo/record.py` needs too.
- `found_jobs.py`: `FoundJobs`, which saves the jobs of the last search and what is known about them, and `JobList`, the answer for the web app. `UsedSearch` is the search that was really used, for the search fields of the web app.
- `cv/hide.py`: `hide`, which suggests what to hide in a CV, and `Piece`
- `cv/career.md` and `cv/career.py`: the rules for the model that reads my career, and `extract_career`, which drops what the CV doesn't show
- `cv/compare.py`: `new_entries` and `gone_entries`, which compare the profile of a new CV with my saved one, `new_stations` and `gone_stations`, which do the same for the career, `with_my_names`, which gives a language the name from my profile, and `Entries`
- `interview/career.py`: `Station` and `Career`, and `load_career` and `save_career`
- `interview/lines.py`: `LineText`, which finds a line in a text despite small differences, and `lines_key`, which is equal for the same lines
- `interview/times.py`: `read_time`, which reads the time of a station, and `gaps`
- `interview/topics.py`: what `interview.json` holds: `Interview`, `Topic`, `Question`, `Gap`, `Sentence` and `Mark`
- `interview/prepare.py`: `prepare`, which makes the topics, or only adds what is new
- `interview/questions.md` and `interview/questions.py`: the rules for the model that asks about my stations, and `ask_questions`
- `interview/facts.md` and `interview/sentences.py`: the rules for the model that writes sentences from my answers, and `write_sentences`
- `interview/check.py`: `find_marks`, which finds what the model has added to my answers
- `interview/answers.py`: what happens to a topic: new answers, new sentences, done and skipped
- `demo/files.py`: where the files of the demo are: `jobs/` (one ad per file, as the BA sends it), `me.toml`, `profile.json`, `career.json`, `interview.json`, `sentences.json`, `signature.png` and `letters.json`
- `demo/board.py`: `DemoBoard`, the job board of the demo, which searches in `jobs/`
- `demo/letters.py`: `RecordedLetters` (what one job has: the first letter, its correction and the shorter one), `load_letters`, `save_letters`, and `NoLettersError` if a job has none
- `demo/writer.py`: `RecordedWriter`, the writer of the demo
- `demo/reader.py`: `RecordedReader`, the model of the demo that reads a CV and leads the interview
- `demo/runs.py`: `open_demo_runs`, `open_demo_found_jobs` and `open_demo_files`, which open the saved runs, the saved jobs and the copies of her files in temporary folders
- `demo/record.py`: `record`, which lets a model write the letters of the demo
- `api/sources.py`: `Sources`, `my_sources` and `demo_sources`, see "The demo"
- `api/app.py`: `create_app`, which puts the API together and refuses other hosts. It takes the `Sources`, so that tests can replace a part of them.
- `api/setup.py`: the route `GET /setup`
- `api/profile.py`: the four routes for my profile, what the draft takes (`VisibleText`) and what it gives (`DraftProfile`, with a `DraftCareer`). The route for the file has no `async`, because reading a PDF can take seconds. So FastAPI runs it in a thread, and the other requests go on.
- `api/jobs.py`: the four routes for jobs, and what they take: `NewSearch` and `HiddenJob`. Also what the other routes get from `create_app`, for example `MyFiles`. Take the paths of my files only from there, because in the demo they are the copies.
- `api/career.py` and `api/contact.py`: the routes for my career and for my contact details
- `api/facts.py`: the routes for my facts, `NewFact`, which the interview takes too, and `refuse_my_contact_details`
- `api/interview.py`: the routes for the interview, what they take, and `ModelAtWork`
- `api/letters.py`: the routes for letters
- `api/desk.py`: `Desk`, which puts the saved runs and the queue together, and what the web app gets from it: `LetterSummary`, `LetterDetails` and the states
- `api/queue.py`: `LetterQueue`, which writes the letters in the background, and `open_queue`
- `api/board.py`: `open_ba`, which opens the real job board, and `SafeBoard`
- `api/errors.py`: `Problem` (the form of an error), `add_error_handlers`, which turns the expected errors into answers, and `why_it_failed`, the reason of a failed letter as the web app may show it
- `api/server.py`: `serve`, which runs the API with the web server uvicorn. It sends uvicorn's line for each request to stderr, except for the requests of a waiting page.
- `files.py`: `read_json`, `write_json` and `write_text` for the small files of the app: never half a file. `read_or_put_aside` renames a damaged one and goes on without it.
- `paths.py`: the data folder with `runs.db`, `letters/`, `found-jobs.json`, `known-jobs.json`, `career.json`, `interview.json`, `me.toml` and `signature.png`, and the `profile.json` of job-match-mcp. `Files` are the four that the web app reads and changes.
- `arguments.py`: `parse_args`, which reads the command line, and one `...Args` class per kind of command
- `output.py`: what the commands print, also the line for each event
- `cli.py`: runs the commands and turns errors into exit codes

Everything else:
- `README.md` and `docs/`: what a recruiter sees first, with four diagrams (SVG, changed by hand) and a picture of the review. The text in the diagrams, their `aria-label` and the alternative texts in the README belong to it, so all of them must stay true:
  - A new version: change the tag in both `uvx` commands.
  - A change in what the model or the job board gets, or in what is refused: `parts.svg` and "What leaves your PC".
  - A change in `cv/hide.py`: `cv.svg`. In the interview: `interview.svg`. In the steps or the check: `letter.svg`, "How a letter is written" and "Known limits".
  - Never write that the code checks "every claim" or that contact details "never" leave the PC. The check misses some false sentences, and what I overlook in my CV goes to the model.
  - The start commands of the web app stand only in its own README, under "Try it". The links here go to `#try-it`, so that heading keeps its name.
  - A diagram must be readable at 850 px, in the light and in the dark mode of GitHub.
  - `docs/review.png` shows only the fictional person.
- `.env.example`: the settings for the model, without a key
- `scripts/record_demo.py`: starts `demo/record.py`, with the command in its docstring. Only I start it.
- `tests/conftest.py`: the `anyio_backend` fixture (asyncio), and an autouse fixture for every test. It sets `XDG_DATA_HOME` to `tmp_path`, starts the test in `tmp_path` and removes all `LLM_...` variables, so no test touches my real files or my `.env`. `sample_files` puts the fictional files and settings there, for the tests that start a letter over the API. `demo_letters` gives the demo short letters of its own, so only one test depends on what a model has written.
- `tests/writing.py`: for the tests of the queue, the desk and the letters in the API. `WaitingWriter` writes until the test gives it an answer, so the test can look around meanwhile.
- `tests/person.py`: a fictional person with two jobs, for the tests of the check with my own text
- `tests/reader.py`: for the tests of the profile, the career and the interview. `FakeReader` is a model that answers at once, and the test can change each answer.
- `tests/pdfs.py`: reads the text and the pictures of a PDF for the tests, and has a tiny PNG and JPG as signatures
- `tests/ba.py`: for the tests of the API. `FakeBA` is a fake job board. `local_client` asks the API as `localhost`, because a plain `TestClient` calls it `testserver` and gets a 400.
- `tests/test_cli.py`: the commands. Fakes replace `JobsucheClient` and the service with the model, so no test needs the network. One test starts the real `cover-letter serve`. It has no profile there, so it asks no job board.
- `tests/test_smoke.py`: the imports, and a LangGraph run that pauses and resumes from a saved file
- `tests/test_graph.py`: the steps and their order. The other tests are named after the module they test. `tests/test_compare.py` is about `claims/compare.py`, and `tests/test_cv_compare.py` about `cv/compare.py`. `tests/test_times.py` and `tests/test_sentences.py` are about `claims/`. Those of `interview/` are `test_lines.py`, `test_station_times.py`, `test_interview_sentences.py` and `test_marks.py` (`check.py`), and `test_interview.py` is about the routes. `test_facts.py` is about the routes for my facts, and `test_letters.py` has the letters whose fact I change or delete.
- `.github/workflows/ci.yml`: one job, `checks`, on every push and pull request
