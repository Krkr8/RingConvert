# SPDX-License-Identifier: GPL-3.0-or-later
"""The user's choices, in ~/.config/ringconvert/settings.json.

Read afresh for every use: the file is tiny, and the Settings window, the
background service and the command line are different processes. A missing or
damaged file, or a value that makes no sense, means the default.
"""

from __future__ import annotations

import dataclasses
import json
import os
from dataclasses import dataclass
from pathlib import Path

DPI_CHOICES = (100, 200, 300, 600)
# Name -> x264 CRF (lower = better and bigger); VP9's follows from it.
VIDEO_QUALITY = {"high": 20, "balanced": 24, "small": 28}


@dataclass(frozen=True)
class Settings:
    image_quality: int = 92  # JPG, WEBP, HEIC, AVIF
    pdf_dpi: int = 200  # PDF pages as images
    video_quality: str = "high"  # a key of VIDEO_QUALITY
    output_folder: str = ""  # "" = next to the original

    def checked(self) -> Settings:
        """The same with every impossible value replaced."""
        default = Settings()

        def number(value, low: int, high: int, fallback: int) -> int:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return fallback
            return int(min(max(value, low), high))

        folder = self.output_folder if isinstance(self.output_folder, str) else ""
        return Settings(
            image_quality=number(self.image_quality, 1, 100, default.image_quality),
            pdf_dpi=number(self.pdf_dpi, 36, 1200, default.pdf_dpi),
            video_quality=self.video_quality if self.video_quality in list(VIDEO_QUALITY) else default.video_quality,
            output_folder=folder if os.path.isabs(folder) else "",
        )


_overrides: dict = {}


def path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "ringconvert" / "settings.json"


def load() -> Settings:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    known = {f.name for f in dataclasses.fields(Settings)}
    data = {k: v for k, v in data.items() if k in known} if isinstance(data, dict) else {}
    return dataclasses.replace(Settings(**data), **_overrides).checked()


def save(settings: Settings) -> None:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    # Written aside and renamed, so a reader never sees half a file.
    draft = target.with_suffix(".new")
    draft.write_text(json.dumps(dataclasses.asdict(settings.checked()), indent=2) + "\n", encoding="utf-8")
    draft.replace(target)


def override(**values) -> None:
    """Replace settings for this process only (command-line options)."""
    _overrides.update({k: v for k, v in values.items() if v is not None})
