# SPDX-License-Identifier: GPL-3.0-or-later
"""File types that are only read, never offered as a target, and text from scans."""

from __future__ import annotations

import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

import pytest
from conftest import ffmpeg_gen, needs

from ringconvert.core import backends, imageops, metadata, ocr, pdf, procs
from ringconvert.core.compress import compress
from ringconvert.core.convert import convert
from ringconvert.core.detect import _MENUS, detect, targets, tools
from ringconvert.core.errors import BackendMissing, RingConvertError, Unsupported

READ_ONLY = {"svg", "ico", "psd", "jxl", "raw", "epub", "avi", "wmv", "flv", "mpg", "3gp", "mts",
             "aac", "wma", "aiff"}

SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="64" height="32">
<rect width="32" height="32" fill="#ff0000"/><text x="34" y="20" font-size="8">Hi</text></svg>"""


@pytest.fixture
def svg(tmp_path) -> Path:
    path = tmp_path / "Drawing.svg"
    path.write_text(SVG, encoding="utf-8")
    return path


def only(result) -> Path:
    assert len(result.outputs) == 1
    return result.outputs[0]


def opened(path):
    from PIL import Image

    img = Image.open(path)
    img.load()
    return img


def psd_bytes(width: int, height: int, colour: tuple[int, int, int]) -> bytes:
    """The smallest valid Photoshop file: no layers, one flat picture."""
    head = b"8BPS" + struct.pack(">H6xHIIHH", 1, 3, height, width, 8, 3)
    planes = b"".join(bytes([c]) * (width * height) for c in colour)
    return head + struct.pack(">III", 0, 0, 0) + struct.pack(">H", 0) + planes


# --- detection and menus


def test_read_only_formats_are_never_offered():
    assert not READ_ONLY & {fmt for menu in _MENUS.values() for fmt in menu}


@pytest.mark.parametrize("name, kind, fmt", [
    ("a.svg", "image", "svg"), ("a.ico", "image", "ico"), ("a.psd", "image", "psd"),
    ("a.jxl", "image", "jxl"), ("a.CR2", "image", "raw"), ("a.nef", "image", "raw"),
    ("a.dng", "image", "raw"), ("a.epub", "document", "epub"), ("a.avi", "video", "avi"),
    ("a.wmv", "video", "wmv"), ("a.flv", "video", "flv"), ("a.mpeg", "video", "mpg"),
    ("a.3gp", "video", "3gp"), ("a.m2ts", "video", "mts"), ("a.aac", "audio", "aac"),
    ("a.wma", "audio", "wma"), ("a.aif", "audio", "aiff"),
])
def test_known_by_name(name, kind, fmt):
    info = detect(Path("/nowhere") / name, mime="application/octet-stream")
    assert (info.kind, info.format) == (kind, fmt)
    assert 1 <= len(targets(info)) <= 9 and fmt not in targets(info)


def test_a_raw_that_looks_like_a_tiff_is_still_a_raw():
    assert detect("/nowhere/a.nef", mime="image/tiff").format == "raw"
    assert detect("/nowhere/a.tif", mime="image/tiff").format == "tiff"


def test_typescript_is_not_a_video():
    assert detect("/nowhere/a.ts", mime="text/plain").kind == "text"


def test_no_compress_or_strip_where_the_format_cannot_be_written(svg):
    info = detect(svg)
    assert "compress" not in tools(info) and "crop" in tools(info)
    assert not metadata.can_strip(info)
    with pytest.raises(Unsupported):
        metadata.strip(info)
    assert sorted(p.name for p in svg.parent.iterdir()) == ["Drawing.svg"]


# --- pictures


@needs("rsvg-convert")
def test_svg_is_drawn_big_enough(svg):
    img = opened(only(convert(svg, "png")))
    assert img.size == (1024, 512)
    assert img.convert("RGBA").getpixel((100, 100)) == (255, 0, 0, 255)
    assert img.convert("RGBA").getpixel((1000, 500))[3] == 0


@needs("rsvg-convert")
def test_a_huge_svg_is_drawn_smaller(tmp_path):
    path = tmp_path / "Poster.svg"
    path.write_text(SVG.replace('width="64" height="32"', 'width="64000" height="800" viewBox="0 0 64000 800"'),
                    encoding="utf-8")
    assert opened(only(convert(path, "png"))).size == (8192, 103)


@needs("rsvg-convert")
def test_a_name_that_looks_like_an_option(svg, monkeypatch, capsys):
    from ringconvert import cli

    svg.rename(svg.with_name("-drawing.svg"))
    monkeypatch.chdir(svg.parent)
    assert cli.main(["--to", "png", "--", "-drawing.svg"]) == 0
    assert opened(svg.with_name("-drawing.png")).size == (1024, 512)


@needs("rsvg-convert", "pymupdf")
def test_svg_to_pdf_stays_a_drawing(svg):
    import pymupdf

    with pymupdf.open(only(convert(svg, "pdf"))) as doc:
        assert doc.page_count == 1
        assert not doc[0].get_images() and doc[0].get_drawings()


@needs("rsvg-convert")
def test_broken_svg_leaves_nothing_behind(tmp_path):
    path = tmp_path / "Bad.svg"
    path.write_text("<svg xmlns='http://www.w3.org/2000/svg'><rect", encoding="utf-8")
    with pytest.raises(RingConvertError):
        convert(path, "png")
    assert [p.name for p in tmp_path.iterdir()] == ["Bad.svg"]


@needs("rsvg-convert")
def test_editing_an_svg_writes_a_png(svg):
    out = only(imageops.crop(svg, (0, 0, 100, 100)))
    assert out.name == "Drawing Cropped.png"
    assert opened(out).size == (100, 100)


def test_ico_uses_its_biggest_picture(tmp_path):
    from PIL import Image

    path = tmp_path / "App.ico"
    Image.new("RGBA", (64, 64), "blue").save(path, sizes=[(16, 16), (64, 64)])
    assert opened(only(convert(path, "png"))).size == (64, 64)


def test_psd(tmp_path):
    path = tmp_path / "Art.psd"
    path.write_bytes(psd_bytes(40, 30, (10, 200, 30)))
    img = opened(only(convert(path, "png")))
    assert img.size == (40, 30) and img.convert("RGB").getpixel((5, 5)) == (10, 200, 30)
    assert only(imageops.crop(path, (0, 0, 10, 10))).suffix == ".png"


@needs("djxl", "cjxl")
def test_jxl(tmp_path, png_rgba):
    path = tmp_path / "Logo.jxl"
    subprocess.run(["cjxl", "--quiet", "-d", "0", png_rgba, path], check=True)
    img = opened(only(convert(path, "webp")))
    assert img.size == (300, 200) and img.mode == "RGBA"


def nef_bytes(jpeg: bytes, orientation: int) -> bytes:
    """A Nikon RAW reduced to what matters here: a TIFF whose sub-directory points at a JPEG."""
    sub = 8 + 2 + 2 * 12 + 4
    start = sub + 2 + 3 * 12 + 4
    ifd0 = struct.pack("<H", 2) + struct.pack("<HHIHH", 0x0112, 3, 1, orientation, 0)
    ifd0 += struct.pack("<HHII", 0x014A, 4, 1, sub) + bytes(4)
    ifd1 = struct.pack("<H", 3) + struct.pack("<HHIHH", 0x0103, 3, 1, 6, 0)
    ifd1 += struct.pack("<HHII", 0x0201, 4, 1, start) + struct.pack("<HHII", 0x0202, 4, 1, len(jpeg)) + bytes(4)
    return b"II*\0" + struct.pack("<I", 8) + ifd0 + ifd1 + jpeg


@needs("exiftool")
def test_raw_uses_the_camera_jpeg_and_its_orientation(tmp_path, jpg):
    path = tmp_path / "Shot.nef"
    path.write_bytes(nef_bytes(jpg.read_bytes(), orientation=6))
    result = convert(path, "png")
    assert opened(only(result)).size == (480, 640)
    assert any("JPEG inside the RAW" in note for note in result.notes)
    assert only(imageops.crop(path, (0, 0, 50, 60))).name.startswith("Shot Cropped.")


@needs("exiftool")
def test_raw_without_a_jpeg_says_so(tmp_path):
    from PIL import Image

    path = tmp_path / "Shot.nef"
    Image.new("RGB", (16, 12)).save(path, "TIFF")
    with pytest.raises(RingConvertError, match="no JPEG inside"):
        convert(path, "png")


# --- books


@pytest.fixture
def epub(tmp_path) -> Path:
    path = tmp_path / "Book.epub"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", """<container version="1.0"
            xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile
            full-path="b.opf" media-type="application/oebps-package+xml"/></rootfiles></container>""")
        z.writestr("b.opf", """<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="i">
            <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="i">x</dc:identifier>
            <dc:title>Book</dc:title><dc:language>en</dc:language></metadata>
            <manifest><item id="c" href="c.xhtml" media-type="application/xhtml+xml"/></manifest>
            <spine><itemref idref="c"/></spine></package>""")
        z.writestr("c.xhtml", """<html xmlns="http://www.w3.org/1999/xhtml"><head><title>c</title></head>
            <body><h1>Chapter One</h1><p>Whales are large.</p></body></html>""")
    return path


@needs("pandoc")
@pytest.mark.parametrize("target", ["txt", "md", "html"])
def test_epub_to_text(epub, target):
    assert detect(epub).format == "epub"
    assert "Whales are large" in only(convert(epub, target)).read_text(encoding="utf-8")


@needs("pandoc", "soffice", "pymupdf")
@pytest.mark.slow
def test_epub_to_pdf_and_docx(epub):
    import pymupdf

    with pymupdf.open(only(convert(epub, "pdf"))) as doc:
        assert "Whales are large" in doc[0].get_text()
    with zipfile.ZipFile(only(convert(epub, "docx"))) as z:
        assert b"Whales" in z.read("word/document.xml")


# --- old video and audio

VIDEO = {"avi": ["-c:v", "mpeg4", "-c:a", "mp3"], "wmv": ["-c:v", "wmv2", "-c:a", "wmav2"],
         "flv": ["-c:v", "flv1", "-c:a", "aac"], "mpg": ["-c:v", "mpeg2video", "-c:a", "mp2"],
         "3gp": ["-c:v", "mpeg4", "-c:a", "aac"], "mts": ["-c:v", "mpeg2video", "-c:a", "ac3", "-f", "mpegts"]}


def codecs(path: Path) -> set[str]:
    proc = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", path],
                          capture_output=True, text=True, check=True)
    return {line.strip(",") for line in proc.stdout.split()}


@needs("ffmpeg")
@pytest.mark.slow
@pytest.mark.parametrize("ext", VIDEO)
def test_old_video(tmp_path, ext):
    path = ffmpeg_gen(tmp_path / f"Clip.{ext}", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=1",
                      "-f", "lavfi", "-i", "sine=duration=1", *VIDEO[ext])
    assert detect(path).format == ext
    assert codecs(only(convert(path, "mp4"))) == {"h264", "mp3" if ext == "avi" else "aac"}
    assert codecs(only(convert(path, "mp3"))) == {"mp3"}
    assert only(metadata.strip(detect(path))).suffix == f".{ext}"
    small = compress(detect(path))
    assert all(p.name == "Clip Compressed.mp4" for p in small.outputs)


@needs("ffmpeg")
@pytest.mark.parametrize("ext", ["aac", "wma", "aiff"])
def test_old_audio(tmp_path, ext):
    path = ffmpeg_gen(tmp_path / f"Tone.{ext}", "-f", "lavfi", "-i", "sine=duration=2")
    assert detect(path).format == ext
    assert codecs(only(convert(path, "mp3"))) == {"mp3"}
    assert only(metadata.strip(detect(path))).suffix == f".{ext}"
    assert ("compress" in tools(detect(path))) == (ext != "aiff")


# --- text from scans


@pytest.fixture
def scan(tmp_path) -> Path:
    """Two pages: a picture of text, then real text."""
    import pymupdf

    with pymupdf.open() as words:
        page = words.new_page()
        page.insert_text((72, 90), "The quick brown fox", fontsize=24)
        page.insert_text((72, 200), "jumps over the lazy dog", fontsize=24)
        picture = page.get_pixmap(dpi=200)
    path = tmp_path / "Scan.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_image(page.rect, pixmap=picture)
        doc.new_page().insert_text((72, 90), "Typed page", fontsize=20)
        doc.save(path)
    return path


@pytest.fixture
def picture_only(tmp_path, scan) -> Path:
    import pymupdf

    path = tmp_path / "Pictures.pdf"
    with pymupdf.open(scan) as doc:
        doc.delete_page(1)
        doc.save(path)
    return path


@needs("tesseract", "pymupdf")
def test_scan_to_text(scan):
    result = convert(scan, "txt")
    text = only(result).read_text(encoding="utf-8")
    assert "quick brown fox" in text and "lazy dog" in text and "Typed page" in text
    assert text.index("lazy dog") < text.index("Typed page")
    assert ocr.NOTE in result.notes


@needs("tesseract", "pymupdf")
@pytest.mark.parametrize("turn", [90, 180, 270])
def test_a_scan_that_is_not_upright(tmp_path, turn):
    import pymupdf

    if ocr.OSD not in ocr._installed():
        pytest.skip("needs tesseract-osd")
    with pymupdf.open() as words, pymupdf.open() as doc:
        page = words.new_page()
        for i in range(12):
            page.insert_text((72, 90 + 40 * i), "The quick brown fox jumps over it", fontsize=20)
        side = doc.new_page()
        side.insert_image(side.rect, pixmap=page.get_pixmap(dpi=150))
        side.set_rotation(turn)
        doc.save(tmp_path / "Turned.pdf")
    text = only(convert(tmp_path / "Turned.pdf", "txt")).read_text(encoding="utf-8")
    assert "quick brown fox" in text


@needs("tesseract", "docx", "pymupdf")
def test_scan_to_docx_is_text(picture_only):
    import docx

    result = convert(picture_only, "docx")
    words = [p.text for p in docx.Document(only(result)).paragraphs]
    assert "The quick brown fox" in words and "jumps over the lazy dog" in words
    assert ocr.NOTE in result.notes


@needs("pymupdf")
def test_scan_without_tesseract_says_what_to_install(scan, monkeypatch):
    monkeypatch.setattr(ocr, "available", lambda: False)
    result = convert(scan, "txt")
    assert "Typed page" in only(result).read_text(encoding="utf-8")
    assert any("dnf install tesseract" in note for note in result.notes)


@needs("pymupdf")
def test_typed_pdf_never_goes_through_ocr(pdf1, monkeypatch):
    monkeypatch.setattr(ocr, "read", lambda img: pytest.fail("OCR on a page with text"))
    assert only(convert(pdf1, "txt")).read_text(encoding="utf-8").startswith("Page 1")


def test_languages(monkeypatch):
    listing = 'List of available languages in "/x" (4):\nara\neng\nosd\nscript/Arabic\n'
    monkeypatch.setattr(backends, "require_program", lambda name: name)
    monkeypatch.setattr(procs, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, listing, ""))
    assert ocr.languages() == ("ara", "eng")


def test_paragraphs():
    assert ocr.paragraphs("one\ntwo\n\n\nthree\n") == ["one two", "three"]


@pytest.mark.parametrize("name, program", [("a.svg", "rsvg-convert"), ("a.jxl", "djxl"), ("a.nef", "exiftool")])
def test_a_missing_program_is_named(tmp_path, monkeypatch, name, program):
    path = tmp_path / name
    path.write_bytes(SVG.encode() if name.endswith("svg") else b"\x00\x01nothing")
    real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda cmd, *a, **k: None if cmd == program else real(cmd, *a, **k))
    with pytest.raises(BackendMissing, match="dnf install"):
        convert(path, "png")
