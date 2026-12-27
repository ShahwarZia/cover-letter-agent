"""Lets a model write the letters of the demo once, into ``demo/letters.json``.

Only you start it, never Claude Code, because it uses your key. Start it in the folder
of the repo, where your ``.env`` is:

    LLM_MODEL=gemini-4-hydrogen,gemini-3.6-flash uv run python scripts/record_demo.py

If a model is overloaded, the next one takes over. So name no small model: it writes
false sentences that our check can't find, and everybody sees these letters.

Six jobs need about 15 requests. If your key allows no more today, start it again
tomorrow: it goes on with the jobs that are not saved yet. To get other letters for a
job, delete its entry in ``letters.json`` and start it again.
"""

import sys

from cover_letter_agent.demo.record import main

if __name__ == "__main__":
    sys.exit(main())
