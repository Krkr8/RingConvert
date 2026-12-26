# SPDX-License-Identifier: GPL-3.0-or-later
import subprocess

import pymupdf
import pytest
from PIL import Image

from conftest import needs
from ringconvert.core import convert, metadata, naming, pdf
from ringconvert.core.detect import detect
from ringconvert.core.errors import PasswordNeeded, RingConvertError


def test_single_page_keeps_name(pdf1):
    [out] = convert(pdf1, "jpg").outputs
    assert out.name == "Page 001.jpg"
    # 200 DPI A4-ish page (pymupdf default page is 595x842 pt).
    assert Image.open(out).size == (1653, 2339)


@pytest.mark.parametrize("target", ["png", "tiff"])
def test_multi_page_numbered(pdf3, target):
    outs = convert(pdf3, target).outputs
    assert [o.name for o in outs] == [f"Report {i}.{target}" for i in (1, 2, 3)]


def test_progress_reported(pdf3):
    seen = []
    convert(pdf3, "png", progress=seen.append)
    assert seen[-1] == 1.0 and len(seen) == 3


def test_to_txt(pdf3):
    [out] = convert(pdf3, "txt").outputs
    text = out.read_text()
    assert "Page 1 of the sample" in text and "Page 3 of the sample" in text


@needs("pdf2docx", "docx")
def test_to_docx(pdf1):
    import docx

    [out] = convert(pdf1, "docx").outputs
    text = "\n".join(p.text for p in docx.Document(out).paragraphs)
    assert "Page 1 of the sample" in text


def test_true_redaction_removes_text(pdf1):
    with pymupdf.open(pdf1) as doc:
        [hit] = doc[0].search_for("SECRET-NUMBER 4242")
    rect = (0, hit.x0 - 2, hit.y0 - 2, hit.width + 4, hit.height + 4)
    [out] = pdf.redact(pdf1, [rect]).outputs
    assert out.name == "Page 001 Redacted.pdf"
    with pymupdf.open(out) as doc:
        text = doc[0].get_text()
        assert "SECRET" not in text and "4242" not in text
        assert "Page 1 of the sample" in text
        assert not doc.metadata.get("author")


def test_annotations_added(pdf1):
    shapes = [
        {"type": "rect", "points": [[60, 60], [300, 110]], "color": "#e8462a"},
        {"type": "arrow", "points": [[400, 300], [300, 150]]},
        {"type": "highlight", "points": [[70, 125], [260, 150]], "color": "#ffd400"},
        {"type": "pen", "points": [[100, 400], [150, 420], [200, 400]]},
        {"type": "text", "points": [[100, 500]], "text": "Look here", "size": 18},
    ]
    [out] = pdf.annotate(pdf1, shapes).outputs
    assert out.name == "Page 001 Annotated.pdf"
    with pymupdf.open(out) as doc:
        kinds = sorted(a.type[1] for a in doc[0].annots())
    assert kinds == sorted(["Square", "Line", "Square", "Ink", "FreeText"])


def test_strip_metadata(pdf1):
    [out] = metadata.strip(detect(pdf1)).outputs
    assert out.name == "Page 001 Clean.pdf"
    with pymupdf.open(out) as doc:
        assert not doc.metadata.get("author") and not doc.metadata.get("title")


@needs("gs")
def test_compress_pdf(pdf1):
    from ringconvert.core.compress import compress

    with pymupdf.open(pdf1) as doc:  # something to gain: a big picture
        noise = Image.effect_noise((1600, 1600), 80).convert("RGB")
        noise.save(pdf1.with_suffix(".png"))
        doc[0].insert_image(pymupdf.Rect(72, 200, 272, 400), filename=pdf1.with_suffix(".png"))
        doc.saveIncr()
    [out] = compress(detect(pdf1)).outputs
    assert out.name == "Page 001 Compressed.pdf"
    with pymupdf.open(out) as doc:
        assert "Page 1 of the sample" in doc[0].get_text()


# ---------------------------------------------------------------- rotated pages, forms, leftovers


def shown(page, rect):
    """`rect` (unrotated page coordinates) where a viewer, and our dialogs, show it."""
    return (rect * page.rotation_matrix).normalize()


def box(rect, page=0, grow=2):
    return (page, rect.x0 - grow, rect.y0 - grow, rect.width + 2 * grow, rect.height + 2 * grow)


def raw(path) -> bytes:
    """Every object and stream of a PDF, uncompressed."""
    with pymupdf.open(path) as doc:
        return doc.tobytes(garbage=0, expand=255, deflate=False)


def dark_box(path, page=0):
    """Bounding box of the non-white pixels of a page, in points."""
    from PIL import ImageOps

    with pymupdf.open(path) as doc:
        img = pdf.render_page(doc, page, dpi=72).convert("L")
    return ImageOps.invert(img).point(lambda v: 255 if v > 40 else 0).getbbox()


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_redaction_on_rotated_pages(tmp_path, rotation):
    src = tmp_path / "Scan.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((100, 100), "SECRET")
        page.insert_text((100, 300), "PUBLIC")
        page.set_rotation(rotation)
        where = shown(page, page.search_for("SECRET")[0])
        doc.save(src)
    [out] = pdf.redact(src, [box(where)]).outputs
    with pymupdf.open(out) as doc:
        assert doc[0].get_text().strip() == "PUBLIC"
        pix = pdf.render_page(doc, 0, dpi=72).convert("RGB")
    centre = (int((where.x0 + where.x1) / 2), int((where.y0 + where.y1) / 2))
    assert max(pix.getpixel(centre)) < 10  # and the black box is where it was drawn


def _form(path, rotation=0):
    with pymupdf.open() as doc:
        page = doc.new_page()
        for i, name in enumerate(("ssn", "city")):
            field = pymupdf.Widget()
            field.field_name, field.field_type = name, pymupdf.PDF_WIDGET_TYPE_TEXT
            field.rect = pymupdf.Rect(100, 100 + 100 * i, 300, 120 + 100 * i)
            field.field_value = f"VALUE-{name}"
            page.add_widget(field)
        page.set_rotation(rotation)
        where = shown(page, pymupdf.Rect(100, 100, 300, 120))
        doc.save(path)
    return path, where


@pytest.mark.parametrize("rotation", [0, 90])
def test_redaction_removes_form_values(tmp_path, rotation):
    src, where = _form(tmp_path / "Form.pdf", rotation)
    [out] = pdf.redact(src, [box(where)]).outputs
    with pymupdf.open(out) as doc:
        assert [w.field_name for w in doc[0].widgets()] == ["city"]
    assert b"VALUE-ssn" not in raw(out)
    assert b"VALUE-city" in raw(out)


def test_redaction_clears_a_shared_field(tmp_path):
    """A field whose value sits in a parent object, with the widget as its kid."""
    src, where = _form(tmp_path / "Shared.pdf")
    with pymupdf.open(src) as doc:
        page = doc[0]
        kid = next(w.xref for w in page.widgets() if w.field_name == "ssn")
        parent = doc.get_new_xref()
        doc.update_object(parent, f"<< /FT /Tx /T (person) /V (VALUE-ssn) /DV (VALUE-ssn) /Kids [{kid} 0 R] >>")
        for key in ("V", "T", "FT"):
            doc.xref_set_key(kid, key, "null")
        doc.xref_set_key(kid, "Parent", f"{parent} 0 R")
        form = int(doc.xref_get_key(doc.pdf_catalog(), "AcroForm")[1].split()[0]) \
            if doc.xref_get_key(doc.pdf_catalog(), "AcroForm")[0] == "xref" else None
        fields = doc.xref_get_key(form, "Fields")[1] if form else doc.xref_get_key(doc.pdf_catalog(), "AcroForm/Fields")[1]
        fields = fields.replace(f"{kid} 0 R", f"{parent} 0 R")
        doc.xref_set_key(form or doc.pdf_catalog(), "Fields" if form else "AcroForm/Fields", fields)
        shared = tmp_path / "Shared 2.pdf"
        doc.save(shared)
    [out] = pdf.redact(shared, [box(where)]).outputs
    assert b"VALUE-ssn" not in raw(out)


def test_redaction_drops_bookmarks_attachments_and_comments(tmp_path):
    src = tmp_path / "Report.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((100, 100), "SECRET")
        page.add_text_annot((110, 90), "SECRET-comment")
        page.add_file_annot((400, 400), b"SECRET-attached", "notes.txt")
        doc.set_toc([[1, "SECRET-heading", 1]])
        doc.embfile_add("original.txt", b"SECRET-embedded")
        doc.save(src)
    result = pdf.redact(src, [(0, 90, 80, 120, 30)])
    [out] = result.outputs
    assert b"SECRET" not in raw(out)
    assert any("ookmarks" in note for note in result.notes)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("shape, expected", [
    ({"type": "rect", "points": [[150, 60], [250, 130]], "color": "#000000", "width": 2}, (150, 60, 250, 130)),
    ({"type": "text", "points": [[100, 80]], "text": "Hello", "size": 30, "color": "#000000"}, (100, 80, 175, 115)),
    ({"type": "text", "points": [[100, 80]], "text": "日本語", "size": 30, "color": "#000000"}, (100, 80, 192, 122)),
])
def test_annotations_land_where_they_were_drawn(tmp_path, rotation, shape, expected):
    src = tmp_path / "Page.pdf"
    with pymupdf.open() as doc:
        doc.new_page(width=400, height=300).set_rotation(rotation)
        doc.save(src)
    [out] = pdf.annotate(src, [shape]).outputs
    got = dark_box(out)
    assert got, "nothing was drawn"
    x0, y0, x1, y1 = expected
    assert got[0] >= x0 - 6 and got[1] >= y0 - 6 and got[2] <= x1 + 6 and got[3] <= y1 + 6
    assert got[2] - got[0] > got[3] - got[1]  # upright, not on its side


def test_arabic_note_is_visible_and_keeps_its_text(pdf1):
    before = dark_box(pdf1)
    [out] = pdf.annotate(pdf1, [{"type": "text", "points": [[100, 500]], "text": "مرحبا", "size": 32}]).outputs
    assert dark_box(out)[3] > before[3] + 100
    with pymupdf.open(out) as doc:
        [note] = list(doc[0].annots())
        assert note.info["content"] == "مرحبا"


# ---------------------------------------------------------------- join and split


def test_join_keeps_the_order_across_kinds(pdf3, jpg, png_rgba):
    with pymupdf.open(pdf3) as doc:
        doc.set_toc([[1, "Chapter", 2]])
        doc.saveIncr()
    seen = []
    [out] = pdf.join([jpg, pdf3, png_rgba], seen.append).outputs
    assert out.name == "Photo Joined.pdf" and seen[-1] == 1.0
    with pymupdf.open(out) as doc:
        assert doc.page_count == 5
        assert "Page 1 of the sample" in doc[1].get_text() and "Page 3 of the sample" in doc[3].get_text()
        assert [len(doc[i].get_images()) for i in (0, 4)] == [1, 1]
        assert doc.get_toc() == [[1, "Photo", 1], [1, "Report", 2], [2, "Chapter", 3], [1, "Logo", 5]]


def test_join_needs_two_files_and_leaves_nothing_on_failure(pdf1, tmp_path):
    with pytest.raises(RingConvertError, match="two files"):
        pdf.join([pdf1])
    broken = tmp_path / "Broken.pdf"
    broken.write_bytes(b"%PDF-1.7 nonsense")
    with pytest.raises(RingConvertError, match="Broken.pdf"):
        pdf.join([pdf1, broken])
    assert not list(tmp_path.glob("*Joined*"))


def test_split(pdf3, pdf1):
    outs = pdf.split(pdf3).outputs
    assert [o.name for o in outs] == ["Report 1.pdf", "Report 2.pdf", "Report 3.pdf"]
    with pymupdf.open(outs[1]) as doc:
        assert doc.page_count == 1 and "Page 2 of the sample" in doc[0].get_text()
    with pytest.raises(RingConvertError, match="only one page"):
        pdf.split(pdf1)


# ---------------------------------------------------------------- locked PDFs


def test_unlock(pdf_locked):
    assert pdf.locked(pdf_locked)
    with pytest.raises(PasswordNeeded):
        convert(pdf_locked, "png")
    assert not pdf.unlock(pdf_locked, "wrong")
    assert pdf.locked(pdf_locked)
    assert pdf.unlock(pdf_locked, "s3same")
    assert len(convert(pdf_locked, "png").outputs) == 2
    pdf.forget([pdf_locked])
    assert pdf.locked(pdf_locked)


@pytest.mark.parametrize("run", [
    lambda p: convert(p, "txt"),
    pytest.param(lambda p: convert(p, "docx"), marks=needs("pdf2docx", "docx")),
    lambda p: metadata.strip(detect(p)),
    lambda p: pdf.redact(p, [(0, 70, 120, 200, 30)]),
    lambda p: pdf.annotate(p, [{"type": "rect", "points": [[10, 10], [50, 50]]}]),
    lambda p: pdf.join([p, p]),
    lambda p: pdf.split(p),
    pytest.param(lambda p: _compress_big(p), marks=needs("gs")),
], ids=["txt", "docx", "strip", "redact", "annotate", "join", "split", "compress"])
def test_everything_works_once_unlocked(pdf_locked, run, monkeypatch):
    commands = []
    popen = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, *a, **k: commands.append((cmd, k.get("env"))) or popen(cmd, *a, **k))
    pdf.unlock(pdf_locked, "s3same")
    result = run(pdf_locked)
    assert result.outputs and "s3same" not in repr(commands)
    for out in result.outputs:
        if out.suffix == ".pdf":
            assert not pdf.locked(out)
            assert pdf.UNLOCKED_NOTE in result.notes


def _compress_big(path):
    from ringconvert.core import compress

    result = naming.Result()
    dst = naming.output_path(path, "pdf", " Compressed")
    compress._pdf(path, dst, result)  # compress() itself drops a copy that isn't smaller
    result.outputs.append(dst)
    return result


def test_metadata_of_an_unlocked_pdf(pdf_locked):
    pdf.unlock(pdf_locked, "s3same")
    assert ("PDF", "pages", "2") in metadata.read(detect(pdf_locked))
