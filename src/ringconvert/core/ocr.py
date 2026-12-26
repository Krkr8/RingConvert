# SPDX-License-Identifier: GPL-3.0-or-later
"""Text from pictures of text, with tesseract. It reads every language that has
a tesseract-langpack-… package installed (English comes with it)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from . import backends, procs
from .errors import RingConvertError

OSD = "osd"  # not a language: finds which way up a page is
MIN_CONFIDENCE = 2.0
DPI = 300  # what tesseract is trained for
NOTE = "The text was read from pictures (OCR): check it for mistakes"


def available() -> bool:
    return backends.which("tesseract") is not None and bool(languages())


def _installed() -> list[str]:
    proc = procs.run([backends.require_program("tesseract"), "--list-langs"])
    # The first line is a heading.
    return sorted(line.strip() for line in proc.stdout.splitlines()[1:] if line.strip())


def languages() -> tuple[str, ...]:
    return tuple(n for n in _installed() if n != OSD and "/" not in n)


def _upright(exe: str, page: Path, img):
    """`img` (saved as `page`) turned the right way up, if tesseract is sure it isn't."""
    # Its own "--psm 1" does this in one go, but leaves short pages upside down.
    found = procs.run([exe, str(page), "-", "--psm", "0", "--dpi", str(DPI)]).stdout
    values = dict(line.split(": ", 1) for line in found.splitlines() if ": " in line)
    try:
        turn, confidence = int(values["Rotate"]), float(values["Orientation confidence"])
    except (KeyError, ValueError):  # hardly any text
        return img
    return img.rotate(-turn, expand=True) if turn and confidence >= MIN_CONFIDENCE else img


def read(img) -> str:
    """The text in the Pillow image `img` (a page at `DPI`)."""
    exe = backends.require_program("tesseract")
    known = languages()
    if not known:
        raise RingConvertError("tesseract has no language installed (dnf install tesseract-langpack-eng)")
    img = img.convert("L")
    with tempfile.TemporaryDirectory(prefix="ringconvert-") as tmp:
        page = Path(tmp) / "page.png"
        img.save(page)
        if OSD in _installed():
            turned = _upright(exe, page, img)
            if turned is not img:
                turned.save(page)
        proc = procs.run([exe, str(page), "-", "-l", "+".join(known), "--dpi", str(DPI)])
    if proc.returncode != 0:
        raise RingConvertError(f"tesseract failed: {proc.stderr.strip()[-300:]}")
    return proc.stdout.replace("\f", "").strip()


def paragraphs(text: str) -> list[str]:
    """Blank lines separate paragraphs; the line ends inside one are the page's."""
    return [" ".join(block.split()) for block in text.split("\n\n") if block.strip()]
