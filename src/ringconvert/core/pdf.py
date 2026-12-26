# SPDX-License-Identifier: GPL-3.0-or-later
"""PDF conversions and tools with PyMuPDF (+ pdf2docx)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Callable

from . import backends, ocr, procs, settings
from . import text as textmod
from .detect import detect
from .errors import BackendMissing, PasswordNeeded, RingConvertError
from .image import pdf_bytes, save_image
from .naming import Result, discard, output_dir, output_path, unique_path

Progress = Callable[[float], None] | None

# Passwords given for locked files, in this process's memory only.
_passwords: dict[Path, str] = {}
UNLOCKED_NOTE = "The new file isn't password protected"


def _open(src: Path):
    pymupdf = backends.require_module("pymupdf")
    try:
        doc = pymupdf.open(src)
    except Exception as exc:
        raise RingConvertError(f"Can't open {src.name}: {exc}") from exc
    if doc.needs_pass and not doc.authenticate(_passwords.get(src.resolve(), "")):
        doc.close()
        raise PasswordNeeded(f"{src.name} is password protected")
    return doc


def locked(src: Path) -> bool:
    """Whether `src` needs a password that hasn't been given yet."""
    try:
        _open(src).close()
    except PasswordNeeded:
        return True
    except RingConvertError:
        pass  # not a PDF, unreadable, …: the job itself reports that
    return False


def unlock(src: Path, password: str) -> bool:
    """Remember `password` for `src` if it is the right one."""
    key = src.resolve()
    _passwords[key] = password
    if locked(src):
        del _passwords[key]
        return False
    return True


def unlocked(src: Path) -> bool:
    return src.resolve() in _passwords


def forget(paths) -> None:
    """Drop the passwords of `paths`."""
    for src in paths:
        _passwords.pop(Path(src).resolve(), None)


def _note_unlocked(src: Path, result: Result) -> None:
    if unlocked(src) and UNLOCKED_NOTE not in result.notes:
        result.notes.append(UNLOCKED_NOTE)


@contextlib.contextmanager
def plain_copy(src: Path, result: Result):
    """`src` itself, or a private unlocked copy for programs that would need
    the password on their command line, where everyone could read it."""
    if not unlocked(src):
        yield src
        return
    _note_unlocked(src, result)
    with tempfile.TemporaryDirectory(prefix="ringconvert-") as tmp, _open(src) as doc:
        copy = Path(tmp) / "unlocked.pdf"
        doc.save(copy)
        yield copy


def open_pdf(src: Path):
    """An open PyMuPDF document (close it, or use it as a context manager)."""
    return _open(src)


def render_page(doc, index: int, dpi: int = 200, alpha: bool = False):
    """Render one page to a Pillow image."""
    from PIL import Image

    pix = doc[index].get_pixmap(dpi=dpi, alpha=alpha)
    return Image.open(io.BytesIO(pix.tobytes("png")))


def to_images(src: Path, fmt: str, progress: Progress = None, dpi: int | None = None,
              name_like: Path | None = None) -> Result:
    """One image per page: `Name.jpg`, or `Name 1.jpg`, `Name 2.jpg`, ...

    Outputs are named and placed after `name_like` (default: `src`), so an
    intermediate PDF in a temp folder can produce images next to the original.
    """
    result = Result()
    name_like = name_like or src
    chosen = settings.load()
    with _open(src) as doc:
        count = doc.page_count
        if count == 0:
            raise RingConvertError(f"{src.name} has no pages")
        folder = output_dir(name_like, result)
        try:
            for i in range(count):
                procs.check()
                stem = name_like.stem if count == 1 else f"{name_like.stem} {i + 1}"
                result.outputs.append(unique_path(folder, stem, fmt))
                save_image(render_page(doc, i, dpi or chosen.pdf_dpi), result.outputs[-1], fmt,
                           quality=chosen.image_quality)
                if progress:
                    progress((i + 1) / count)
        except BaseException:
            discard(*result.outputs)
            raise
    return result


def _page_texts(doc, src: Path, result: Result, progress: Progress = None) -> list[str]:
    """The text of each page; pages that are only a picture go through OCR."""
    texts, pictures = [], 0
    readable = ocr.available()
    for i, page in enumerate(doc):
        procs.check()
        text = page.get_text("text", sort=True)
        if not text.strip() and page.get_images():
            pictures += 1
            if readable:
                text = ocr.read(render_page(doc, i, dpi=ocr.DPI))
        texts.append(text)
        if progress:
            progress((i + 1) / doc.page_count)
    if pictures and readable:
        result.notes.append(ocr.NOTE)
    elif pictures:
        result.notes.append(f"{src.name} has pages that are only pictures; to read them: "
                            f"{backends.HINTS['tesseract']}")
    elif not any(text.strip() for text in texts):
        result.notes.append(f"{src.name} has no text")
    return texts


def to_txt(src: Path, progress: Progress = None) -> Result:
    result = Result()
    with _open(src) as doc:
        text = "\n\f".join(_page_texts(doc, src, result, progress))
    dst = output_path(src, "txt", result=result)
    dst.write_text(text, encoding="utf-8")
    result.outputs.append(dst)
    return result


def to_docx(src: Path, progress: Progress = None) -> Result:
    if not backends.has_module("pdf2docx"):
        raise BackendMissing("pdf2docx", backends.HINTS["pdf2docx"])
    result = Result()
    with _open(src) as doc:
        scan = all(not page.get_text().strip() for page in doc) and any(page.get_images() for page in doc)
        if scan and ocr.available():
            return _scan_to_docx(doc, src, result, progress)
    if scan:
        result.notes.append(f"{src.name} is a scan, so the document holds pictures; to get text: "
                            f"{backends.HINTS['tesseract']}")
    dst = output_path(src, "docx", result=result)
    task = json.dumps({"src": str(src), "dst": str(dst), "password": _passwords.get(src.resolve())})
    # The same Python with the same import path, wherever RingConvert runs from.
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
    try:
        proc = procs.run([sys.executable, "-m", "ringconvert.core.pdf2docx_worker"], input=task, env=env)
        if proc.returncode != 0:
            raise RingConvertError(f"PDF to DOCX failed: {proc.stderr.strip()[-300:]}")
    except BaseException:
        discard(dst)
        raise
    if progress:
        progress(1.0)
    result.outputs.append(dst)
    return result


def _scan_to_docx(doc, src: Path, result: Result, progress: Progress) -> Result:
    """The words of a scan as plain paragraphs, one page of text per page."""
    docx = backends.require_module("docx")
    texts = _page_texts(doc, src, result, progress)
    document = docx.Document()
    for i, text in enumerate(texts):
        if i:
            document.add_page_break()
        for paragraph in ocr.paragraphs(text):
            document.add_paragraph(paragraph)
    dst = output_path(src, "docx", result=result)
    try:
        document.save(str(dst))
    except BaseException:
        discard(dst)
        raise
    result.outputs.append(dst)
    return result


def _save(doc, dst: Path) -> None:
    doc.save(dst, garbage=4, deflate=True, clean=True)


def strip_metadata(src: Path, dst: Path, result: Result) -> None:
    """Remove the info dictionary and XMP metadata."""
    _note_unlocked(src, result)
    with _open(src) as doc:
        doc.set_metadata({})
        doc.del_xml_metadata()
        _save(doc, dst)


def read_metadata(src: Path) -> list[tuple[str, str, str]]:
    with _open(src) as doc:
        rows = [("PDF", key, str(value)) for key, value in (doc.metadata or {}).items() if value]
        rows.append(("PDF", "pages", str(doc.page_count)))
        if doc.get_xml_metadata():
            rows.append(("XMP", "xmp", "present"))
    return rows


def _remove_leftovers(doc) -> bool:
    """Drop what may repeat redacted text away from the page: bookmarks,
    attachments, thumbnails, the tag tree (alternative texts) and the XFA copy
    of a form. True if there were bookmarks or attachments."""
    pymupdf = backends.require_module("pymupdf")
    found = bool(doc.get_toc()) or doc.embfile_count() > 0
    for page in doc:
        for annot in list(page.annots(types=[pymupdf.PDF_ANNOT_FILE_ATTACHMENT])):
            page.delete_annot(annot)
            found = True
    doc.set_toc([])
    for name in doc.embfile_names():
        doc.embfile_del(name)
    doc.scrub(attached_files=False, clean_pages=False, embedded_files=False, hidden_text=False,
              javascript=False, metadata=True, redactions=False, remove_links=False,
              reset_fields=False, reset_responses=True, thumbnails=True, xml_metadata=True)
    catalog = doc.pdf_catalog()
    for key in ("StructTreeRoot", "MarkInfo"):
        doc.xref_set_key(catalog, key, "null")
    kind, form = doc.xref_get_key(catalog, "AcroForm")
    if kind == "xref":
        doc.xref_set_key(int(form.split()[0]), "XFA", "null")
    elif kind == "dict":
        doc.xref_set_key(catalog, "AcroForm/XFA", "null")
    return found


def _clear_orphaned_fields(doc) -> None:
    """Empty form fields that no longer show on any page: a field's value can
    sit in a parent object that outlives the widget deleted from the page."""
    alive = set()
    for page in doc:
        for widget in page.widgets():
            xref = widget.xref
            while xref and xref not in alive:
                alive.add(xref)
                kind, parent = doc.xref_get_key(xref, "Parent")
                xref = int(parent.split()[0]) if kind == "xref" else 0
    for xref in range(1, doc.xref_length()):
        if xref in alive or doc.xref_get_key(xref, "T")[0] == "null":
            continue
        for key in ("V", "DV", "RV"):
            if doc.xref_get_key(xref, key)[0] != "null":
                doc.xref_set_key(xref, key, "null")


def redact(src: Path, rects: list[tuple[int, float, float, float, float]]) -> Result:
    """True redaction: remove text, images, vector art, form fields and
    comments under each box.

    `rects` are (page index, x, y, w, h) in PDF points, origin top-left, on the
    page as shown (a rotated page's boxes are in its rotated coordinates).
    """
    pymupdf = backends.require_module("pymupdf")
    result = Result()
    dst = output_path(src, "pdf", " Redacted", result)
    try:
        with _open(src) as doc:
            boxes: dict[int, list] = {}
            for page_no, x, y, w, h in rects:
                if not 0 <= page_no < doc.page_count:
                    raise RingConvertError(f"Page {page_no + 1} doesn't exist")
                shown = pymupdf.Rect(x, y, x + w, y + h)
                # PyMuPDF wants the coordinates of the page before its rotation.
                box = (shown * doc[page_no].derotation_matrix).normalize()
                boxes.setdefault(page_no, []).append(box)
            for page_no, areas in boxes.items():
                page = doc[page_no]
                # Redaction only covers these: take them out themselves.
                for widget in list(page.widgets()):
                    if any(widget.rect.intersects(area) for area in areas):
                        page.delete_widget(widget)
                for annot in list(page.annots()):
                    if any(annot.rect.intersects(area) for area in areas):
                        page.delete_annot(annot)
                for area in areas:
                    page.add_redact_annot(area, fill=(0, 0, 0))
                page.apply_redactions(
                    images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                    graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                )
            _clear_orphaned_fields(doc)
            _note_unlocked(src, result)
            # Redacted files shouldn't leak authorship or earlier revisions either.
            if _remove_leftovers(doc):
                result.notes.append("Bookmarks and attached files were left out: "
                                    "they can repeat what you hid")
            doc.set_metadata({})
            doc.del_xml_metadata()
            _save(doc, dst)
    except BaseException:
        discard(dst)
        raise
    result.outputs.append(dst)
    return result


def _rgb(color: str) -> tuple[float, float, float]:
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))


# Text pictures (see _add_text) are drawn this much larger than shown.
STAMP_SCALE = 4


def _add_text(page, x: float, y: float, text: str, size: float, color: str) -> None:
    """A text note with its top left corner at (x, y) on the page as shown."""
    pymupdf = backends.require_module("pymupdf")
    try:
        text.encode("latin-1")
    except UnicodeEncodeError:
        # PDF's built-in fonts, which editable text notes use, stop at Latin-1:
        # stamp a picture of the text instead and keep the words in its contents.
        img = textmod.render(text, size * STAMP_SCALE, tuple(round(c * 255) for c in _rgb(color)))
        shown = pymupdf.Rect(x, y, x + img.width / STAMP_SCALE, y + img.height / STAMP_SCALE)
        data = io.BytesIO()
        img.rotate(page.rotation, expand=True).save(data, "PNG")
        annot = page.add_stamp_annot((shown * page.derotation_matrix).normalize(), stamp=data.getvalue())
        annot.set_info(content=text)
        annot.update()
        return
    lines = text.splitlines() or [""]
    width = max(pymupdf.get_text_length(line, "helv", size) for line in lines) + size
    height = len(lines) * size * 1.3 + size * 0.5
    shown = pymupdf.Rect(x, y, x + width, y + height)
    page.add_freetext_annot((shown * page.derotation_matrix).normalize(), text, fontsize=size,
                            text_color=_rgb(color), rotate=page.rotation)


def annotate(src: Path, shapes: list[dict]) -> Result:
    """Add real PDF annotations (still editable in other viewers).

    Each shape is a dict like the image annotator's, plus "page" (index);
    coordinates are PDF points, origin top-left, on the page as shown. See
    imageops.annotate.
    """
    pymupdf = backends.require_module("pymupdf")
    result = Result()
    dst = output_path(src, "pdf", " Annotated", result)
    try:
        with _open(src) as doc:
            _note_unlocked(src, result)
            for shape in shapes:
                page = doc[int(shape.get("page", 0))]
                kind = shape["type"]
                color = _rgb(shape.get("color", "#e8462a"))
                width = float(shape.get("width", 3))
                if kind == "text":
                    _add_text(page, *shape["points"][0], shape.get("text", ""),
                              float(shape.get("size", 16)), shape.get("color", "#e8462a"))
                    continue
                pts = [pymupdf.Point(*p) * page.derotation_matrix for p in shape.get("points", [])]
                if kind == "rect":
                    annot = page.add_rect_annot(pymupdf.Rect(pts[0], pts[1]).normalize())
                    annot.set_colors(stroke=color)
                elif kind == "highlight":
                    annot = page.add_rect_annot(pymupdf.Rect(pts[0], pts[1]).normalize())
                    annot.set_colors(stroke=color, fill=color)
                    annot.set_opacity(0.35)
                    width = 0
                elif kind == "arrow":
                    annot = page.add_line_annot(pts[0], pts[1])
                    annot.set_colors(stroke=color, fill=color)
                    annot.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_CLOSED_ARROW)
                elif kind == "pen":
                    annot = page.add_ink_annot([[(p.x, p.y) for p in pts]])
                    annot.set_colors(stroke=color)
                else:
                    raise RingConvertError(f"Unknown annotation type {kind!r}")
                annot.set_border(width=width)
                annot.update()
            _save(doc, dst)
    except BaseException:
        discard(dst)
        raise
    result.outputs.append(dst)
    return result


def join(paths: list[Path], progress: Progress = None) -> Result:
    """One PDF, " Joined", from PDFs and images in the order given."""
    pymupdf = backends.require_module("pymupdf")
    if len(paths) < 2:
        raise RingConvertError("Joining needs at least two files")
    result = Result()
    dst = output_path(paths[0], "pdf", " Joined", result)
    try:
        with pymupdf.open() as doc:
            bookmarks = []
            for i, path in enumerate(paths):
                procs.check()
                if detect(path).kind == "image":
                    part = pymupdf.open(stream=pdf_bytes(path), filetype="pdf")
                else:
                    part = _open(path)
                    _note_unlocked(path, result)
                with part:
                    first = doc.page_count
                    # A bookmark per file, with the file's own bookmarks under it.
                    bookmarks.append([1, path.stem, first + 1])
                    bookmarks += [[level + 1, title, page + first] for level, title, page in part.get_toc()
                                  if page > 0]
                    doc.insert_pdf(part)
                if progress:
                    progress((i + 1) / len(paths))
            doc.set_toc(bookmarks)
            _save(doc, dst)
    except BaseException:
        discard(dst)
        raise
    result.outputs.append(dst)
    return result


def split(src: Path, progress: Progress = None) -> Result:
    """One PDF per page: `Name 1.pdf`, `Name 2.pdf`, …"""
    pymupdf = backends.require_module("pymupdf")
    result = Result()
    with _open(src) as doc:
        if doc.page_count < 2:
            raise RingConvertError(f"{src.name} has only one page")
        _note_unlocked(src, result)
        folder = output_dir(src, result)
        try:
            for i in range(doc.page_count):
                procs.check()
                result.outputs.append(unique_path(folder, f"{src.stem} {i + 1}", "pdf"))
                with pymupdf.open() as page:
                    page.insert_pdf(doc, from_page=i, to_page=i)
                    _save(page, result.outputs[-1])
                if progress:
                    progress((i + 1) / doc.page_count)
        except BaseException:
            discard(*result.outputs)
            raise
    return result


def page_count(src: Path) -> int:
    with _open(src) as doc:
        return doc.page_count
