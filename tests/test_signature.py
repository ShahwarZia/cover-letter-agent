from pathlib import Path

import pytest

from cover_letter_agent.export.pdf import ExportError
from cover_letter_agent.export.signature import find_signature


def test_without_a_picture_there_is_no_signature(tmp_path: Path) -> None:
    assert find_signature(tmp_path / "signature.png") is None


@pytest.mark.parametrize("name", ["signature.jpg", "signature.jpeg"])
def test_a_jpg_alone_is_refused(name: str, tmp_path: Path) -> None:
    jpg = tmp_path / name
    jpg.touch()
    with pytest.raises(ExportError) as caught:
        find_signature(tmp_path / "signature.png")
    assert str(caught.value) == (
        f"{jpg}: convert this picture to signature.png, a new name is not enough. A "
        "JPG can hold the place and the time of the photo, and the company would get "
        "them too"
    )


def test_a_jpg_next_to_the_png_does_not_matter(tmp_path: Path) -> None:
    png = tmp_path / "signature.png"
    png.touch()
    (tmp_path / "signature.jpg").touch()
    assert find_signature(png) == png
