# SPDX-License-Identifier: GPL-3.0-or-later
import pytest
from PIL import Image

from ringconvert import cli
from ringconvert.core import convert, media, settings
from ringconvert.core.settings import Settings


def test_round_trip():
    assert settings.load() == Settings()
    mine = Settings(image_quality=70, pdf_dpi=300, video_quality="small", output_folder="/tmp")
    settings.save(mine)
    assert settings.load() == mine


@pytest.mark.parametrize("text, expected", [
    ("not json", Settings()),
    ("[1, 2]", Settings()),
    ('{"image_quality": 900, "pdf_dpi": -5}', Settings(image_quality=100, pdf_dpi=36)),
    ('{"image_quality": "big", "video_quality": ["x"], "output_folder": 7}', Settings()),
    ('{"output_folder": "relative/dir", "from_the_future": 1, "pdf_dpi": 150}', Settings(pdf_dpi=150)),
])
def test_damaged_files_mean_defaults(text, expected):
    settings.path().parent.mkdir(parents=True)
    settings.path().write_text(text)
    assert settings.load() == expected


def test_quality_and_dpi_are_used(jpg, pdf1):
    [good] = convert(jpg, "webp").outputs
    [page] = convert(pdf1, "png").outputs
    settings.save(Settings(image_quality=40, pdf_dpi=100))
    [small] = convert(jpg, "webp").outputs
    [low] = convert(pdf1, "png").outputs
    assert small.stat().st_size < good.stat().st_size
    assert Image.open(page).width == 1653 and Image.open(low).width in (826, 827)


def test_video_quality_is_used():
    settings.save(Settings(video_quality="small"))
    args = media.video_args("webm")
    assert args[args.index("-crf") + 1] == "41"  # 28 on x264's scale
    args = media.video_args("webm", quality=20)  # Compress brings its own
    assert args[args.index("-crf") + 1] == "33"


def test_output_folder(jpg, pdf3, tmp_path):
    chosen = tmp_path / "Results"
    chosen.mkdir()
    settings.save(Settings(output_folder=str(chosen)))
    assert convert(jpg, "png").outputs == [chosen / "Photo.png"]
    assert [p.parent for p in convert(pdf3, "png").outputs] == [chosen] * 3
    chosen.rename(tmp_path / "Gone")
    result = convert(jpg, "png")
    assert result.outputs == [jpg.with_suffix(".png")]
    assert "Results" in result.notes[0]


def test_command_line_options_win(jpg, tmp_path):
    settings.save(Settings(image_quality=100))
    out = tmp_path / "out"
    out.mkdir()
    assert cli.main([str(jpg), "--to", "webp", "--quality", "30", "--output-dir", str(out), "-q"]) == 0
    assert (out / "Photo.webp").stat().st_size > 0
    assert settings.load().image_quality == 30  # for this process
    settings._overrides.clear()
    assert settings.load().image_quality == 100  # the file is untouched
