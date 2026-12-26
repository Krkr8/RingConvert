# SPDX-License-Identifier: GPL-3.0-or-later
import pytest
from PIL import Image

from conftest import needs
from ringconvert.core import backends, convert
from ringconvert.core.errors import Unsupported
from ringconvert.core.image import open_image

IMAGE_TARGETS = ["png", "webp", "heic", "gif", "avif", "bmp", "tiff"]


@needs("pillow_heif")
@pytest.mark.parametrize("target", IMAGE_TARGETS)
def test_jpg_to_image(jpg, target):
    [out] = convert(jpg, target).outputs
    assert out.name == f"Photo.{target}"
    img = open_image(out)
    assert img.size == (640, 480)
    # Spot-check a pixel inside the red circle survived.
    r, g, b = img.convert("RGB").getpixel((270, 230))
    assert r > 180 and g < 120 and b < 100


@needs("pillow_heif")
@pytest.mark.parametrize("target", ["jpg", "webp", "heic", "avif", "gif", "bmp", "tiff"])
def test_transparent_png(png_rgba, target):
    if target == "avif" and not (backends.pillow_supports_avif() or backends.which("avifenc")):
        pytest.skip("the ffmpeg AVIF fallback can't keep alpha; needs avifenc or Pillow AVIF")
    [out] = convert(png_rgba, target).outputs
    img = open_image(out).convert("RGBA")
    assert img.size == (300, 200)
    corner = img.getpixel((2, 2))
    if target in ("jpg", "bmp"):
        assert corner[:3] == (255, 255, 255)  # flattened onto white
    else:
        assert corner[3] < 50  # still transparent


@needs("pillow_heif")
@pytest.mark.parametrize("fmt", ["heic", "avif", "webp"])
def test_modern_formats_as_input(jpg, fmt):
    [middle] = convert(jpg, fmt).outputs
    [out] = convert(middle, "png").outputs
    assert Image.open(out).size == (640, 480)


def test_animation_kept(gif_animated):
    [out] = convert(gif_animated, "webp").outputs
    assert getattr(Image.open(out), "n_frames", 1) == 4


@needs("img2pdf")
def test_image_to_pdf(jpg, png_rgba):
    import pymupdf

    [out] = convert(jpg, "pdf").outputs
    with pymupdf.open(out) as doc:
        assert doc.page_count == 1
        # img2pdf embeds the JPEG untouched (lossless).
        xref = doc[0].get_images()[0][0]
        assert doc.extract_image(xref)["ext"] == "jpeg"
    [out] = convert(png_rgba, "pdf").outputs
    with pymupdf.open(out) as doc:
        assert doc.page_count == 1


@needs("docx")
def test_image_to_docx(jpg):
    import docx

    [out] = convert(jpg, "docx").outputs
    assert len(docx.Document(out).inline_shapes) == 1


def test_same_format_refused(jpg):
    with pytest.raises(Unsupported):
        convert(jpg, "jpeg")


@pytest.fixture
def tiff_pages(tmp_path):
    pages = [Image.new("RGB", (60, 40), color) for color in ("#ff0000", "#00ff00", "#0000ff")]
    path = tmp_path / "Fax.tiff"
    pages[0].save(path, save_all=True, append_images=pages[1:])
    return path


@pytest.mark.parametrize("target", ["jpg", "png", "webp", "gif"])
def test_every_tiff_page_becomes_an_image(tiff_pages, target):
    outs = convert(tiff_pages, target).outputs
    assert [o.name for o in outs] == [f"Fax {i}.{target}" for i in (1, 2, 3)]
    assert [getattr(Image.open(o), "n_frames", 1) for o in outs] == [1, 1, 1]
    r, g, b = Image.open(outs[2]).convert("RGB").getpixel((30, 20))
    assert b > 240 and r < 15 and g < 15


def test_tiff_pages_to_pdf(tiff_pages):
    import pymupdf

    [out] = convert(tiff_pages, "pdf").outputs
    with pymupdf.open(out) as doc:
        assert doc.page_count == 3


@needs("docx")
def test_tiff_pages_to_docx(tiff_pages):
    import docx

    [out] = convert(tiff_pages, "docx").outputs
    assert len(docx.Document(out).inline_shapes) == 3


def test_animation_to_still_says_so(gif_animated):
    result = convert(gif_animated, "jpg")
    assert len(result.outputs) == 1
    assert any("first frame" in n for n in result.notes)


def test_phone_photo_with_a_second_picture_inside(tmp_path):
    """Phones store JPEGs with an extra picture (MPO): not an animation, and still rotated."""
    photo, extra = Image.new("RGB", (80, 40), "red"), Image.new("RGB", (20, 10), "blue")
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees to show
    path = tmp_path / "Phone.jpg"
    photo.save(path, "MPO", save_all=True, append_images=[extra], exif=exif.tobytes())
    assert Image.open(path).n_frames == 2
    result = convert(path, "png")
    img = Image.open(result.outputs[0])
    assert img.size == (40, 80) and getattr(img, "n_frames", 1) == 1
    assert not result.notes
