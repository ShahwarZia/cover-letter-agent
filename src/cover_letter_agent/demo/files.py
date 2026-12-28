"""Where the files of the demo are. They belong to the program, not to you."""

from pathlib import Path

_DEMO = Path(__file__).parent

JOBS = _DEMO / "jobs"  # one ad per file, in the form in which the BA sends it

# The fictional person, in the same form as your own two files. She is not the person of
# the sample: that one belongs to the tests and has too few facts for six letters.
# Her job has an end on purpose. With "seit 2021", a letter that was written once would
# say a wrong number of years after a while.
ME_FILE = _DEMO / "me.toml"
PROFILE_FILE = _DEMO / "profile.json"
# Drawn for her. So you see how a signature comes into the letter with the approval.
SIGNATURE_FILE = _DEMO / "signature.png"

# What a model wrote for each job. scripts/record_demo.py makes this file.
LETTERS_FILE = _DEMO / "letters.json"
