"""The picture of your signature. Only the export gets it, and no run saves it."""

from collections.abc import Callable
from pathlib import Path

from cover_letter_agent.export.pdf import ExportError
from cover_letter_agent.inputs.job import Job

# The picture for a letter, or None for an empty space above your name.
type PickSignature = Callable[[Job], Path | None]


def find_signature(png: Path) -> Path | None:
    """``png``, or None if there is no such file.

    Raises ``ExportError`` for a JPG. A phone writes the time and often the place into
    it, and Typst copies all of that into the PDF. From a PNG it takes only the pixels.
    """
    if png.exists():
        return png
    for suffix in (".jpg", ".jpeg"):
        jpg = png.with_suffix(suffix)
        if jpg.exists():
            raise ExportError(
                f"{jpg}: convert this picture to {png.name}, a new name is not enough. "
                "A JPG can hold the place and the time of the photo, and the company "
                "would get them too"
            )
    return None
