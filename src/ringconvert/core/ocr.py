# SPDX-License-Identifier: GPL-3.0-or-later
"""Text from pictures of text, with tesseract. It reads every language that has
a tesseract-langpack-… package installed (English comes with it)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from . import backends, procs
from .errors import RingConvertError

DPI = 300  # what tesseract is trained for
NOTE = "The text was read from pictures (OCR): check it for mistakes"


def available() -> bool:
    return backends.which("tesseract") is not None and bool(languages())


def languages() -> tuple[str, ...]:
    proc = procs.run([backends.require_program("tesseract"), "--list-langs"])
    # The first line is a heading; "osd" only finds the direction of a page.
    names = [line.strip() for line in proc.stdout.splitlines()[1:]]
    return tuple(sorted(n for n in names if n and n != "osd" and "/" not in n))


def read(img) -> str:
    """The text in the Pillow image `img` (a page at `DPI`)."""
    exe = backends.require_program("tesseract")
    if not languages():
        raise RingConvertError("tesseract has no language installed (dnf install tesseract-langpack-eng)")
    with tempfile.TemporaryDirectory(prefix="ringconvert-") as tmp:
        page = Path(tmp) / "page.png"
        img.convert("L").save(page)
        proc = procs.run([exe, str(page), "-", "-l", "+".join(languages()), "--dpi", str(DPI)])
    if proc.returncode != 0:
        raise RingConvertError(f"tesseract failed: {proc.stderr.strip()[-300:]}")
    return proc.stdout.replace("\f", "").strip()


def paragraphs(text: str) -> list[str]:
    """Blank lines separate paragraphs; the line ends inside one are the page's."""
    return [" ".join(block.split()) for block in text.split("\n\n") if block.strip()]
