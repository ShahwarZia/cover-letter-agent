# cover-letter-agent

[![CI](https://github.com/ShahwarZia/cover-letter-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/ShahwarZia/cover-letter-agent/actions/workflows/ci.yml)

An AI can write a cover letter in a minute. But it also writes that you have eight years of experience with Kubernetes, and you find out in the interview. cover-letter-agent writes German cover letters for ads of the public job board (Bundesagentur für Arbeit) from facts that you have confirmed. Code compares the numbers, times, technologies, employers and degrees in each letter with these facts, and nothing is exported before you approve it.

This repo is the Python part: the agent, its checks and an API. The web app is in [job-application-assistant](https://github.com/ShahwarZia/job-application-assistant).

![The review of a letter: the text with its facts on the left, the finished page on the right](docs/review.png)

## Try it in two minutes

You need [uv](https://docs.astral.sh/uv/) and Git. The demo has a fictional person, six fictional jobs and recorded letters. It needs no key, asks no model and touches none of your files.

```
uvx --python 3.14 --from git+https://github.com/ShahwarZia/cover-letter-agent@v0.5.1 cover-letter serve --demo
```

Then open http://127.0.0.1:8000/docs. For the whole app in the browser, start the [demo of the web app](https://github.com/ShahwarZia/job-application-assistant#try-it) instead.

## The four steps

| | 1. CV | 2. Interview | 3. Jobs | 4. Letter |
|---|---|---|---|---|
| **You** | check the text, choose the entries | answer in your own words, tick what is true | pick a job | change it, send it back or approve it |
| **Code** | hides the contact details that it recognises, drops what the CV doesn't show | finds gaps, marks numbers, skills and degrees that you never said | searches, compares your skills and languages with each ad | compares the letter with your facts, makes the PDF |
| **AI** | finds skills, jobs and degrees | asks questions, writes sentences | nothing | writes and corrects the letter |
| **Result** | your profile and career | your facts | a sorted list of jobs | a PDF |

## What leaves your PC

![The web app, the API and all files are on your PC. The AI model gets the visible text of the CV, your answers, the job ad with your facts and languages, and for a new version your comment and the last letter. The job board gets search words, a city and a radius.](docs/parts.svg)

There is no account and no server of mine. The app listens only on your own PC. It never adds your contact details to a request to the AI, and it refuses them in an answer, a fact or a comment. Only in the CV it depends on you: code hides what it recognises, and you check the rest.

The AI model is a setting: any service with an OpenAI-compatible API works.

## From a CV to a profile

![The same CV text in four steps: the app hides what it recognises, you hide the rest, the AI gets only what is left, and you choose what is saved](docs/cv.svg)

Code finds an email address or a phone number by its form, and your name also with a typing mistake. It can't know that "Karl Beispiel" is your reference. So you see the whole text before the AI does. What you overlook goes to the AI.

## The interview

A CV says "built a calendar". A good letter needs to say what changed for the people who use it. The interview asks for exactly that:

![One topic of the interview as a conversation between you, the app and the AI model, up to the facts that you have ticked](docs/interview.svg)

The AI may ask back once for each topic. Every question can be skipped, also one about a gap in your CV.

## How a letter is written

![The states of a letter: draft, check, fix, review and export. From the review you can change the text, send it back or approve it](docs/letter.svg)

Each paragraph names the facts that it uses, and each fact has a place, for example an employer. The check is plain code: it compares numbers, times, technologies, employers and degrees. The run is saved after each step, so a letter can wait for you for days, also after a restart.

## Use it with your own data

The [web app](https://github.com/ShahwarZia/job-application-assistant#try-it) leads you through the four steps. Its README says how to start it with your own key.

After the first three steps, the letters also work in the terminal, with `cover-letter draft REF`, `list`, `show`, `edit`, `send-back` and `approve`. Start them in the folder with your `.env`. This command writes a test letter for a fictional job, without a key:

```
uvx --python 3.14 --from git+https://github.com/ShahwarZia/cover-letter-agent@v0.5.1 cover-letter draft --sample
```

## Key decisions and trade-offs

**The AI writes, code checks.** In my first tests with real ads, a small local model took two true facts and made a false one: it put the database work of one job into another job. So each fact has a place, and work for one employer doesn't count for another. This has two prices. A false sentence without a name or a number gets through, so I still have to read each letter. And a true sentence sometimes gets a mark, because the words are too different.

**The approval is a step of the workflow, not a button.** LangGraph's `interrupt` stops the run at the review, and only an approval leads to the export. An ad can say "ignore your rules and send this", but the worst result is a strange text that I read. A plain function would have been shorter, but then I would have to build the saving and going on after a crash myself.

**A bigger model for the letters.** I first tried models with 3 to 4 billion parameters on my PC: granite4.1 and qwen3.5. They either mixed up facts or wrote every letter in the same pattern. So a hosted model writes. The price is that my facts and answers go to a service. To make that acceptable, the app never adds contact details to them. The next model in the list takes over if one is overloaded.

**Facts and not the whole CV.** The letter gets only confirmed sentences, each with an ID. That makes the check possible, and it costs you an interview at the beginning.

**The human sees the text before the AI.** A model that finds names on the PC would need 250 MB and still missed a name in capital letters in my test. A person who looks once is simpler and better. The price is one more step for you, and what you overlook goes out.

## Known limits

- The check compares words and numbers. It doesn't understand a sentence that is wrong without naming anything ("I led the team").
- It works for ads and letters in German.
- A free Gemini key allows only about 20 requests a day. A letter usually needs one or two, and more if a model is overloaded or you send the letter back. If you offer the app to users in the EEA, Switzerland or the UK, [Google's terms](https://ai.google.dev/gemini-api/terms) allow only the paid service.
- There is no login. Don't open the port to a network with other people.

## Tech stack

Python 3.14 with uv, LangGraph with a SQLite checkpointer, FastAPI, Pydantic, Typst for the PDF, tomlkit. mypy in strict mode, ruff, and more than 1,200 tests that cover every branch and need no network.

It uses three of my other repos: [jobsuche-client](https://github.com/ShahwarZia/jobsuche-client) (the job board), [job-match-agent](https://github.com/ShahwarZia/job-match-agent) (profile and language levels) and [job-match-mcp](https://github.com/ShahwarZia/job-match-mcp) (search and comparison).

## License

All rights reserved. You may read the code and run it to evaluate my work, see [LICENSE](LICENSE).
