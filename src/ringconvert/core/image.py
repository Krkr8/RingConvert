# SPDX-License-Identifier: GPL-3.0-or-later
"""Image <-> image conversion with Pillow (+ pillow-heif, AVIF fallbacks)."""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import backends, procs, settings
from .detect import detect
from .errors import BackendMissing, RingConvertError
from .naming import Result, discard, output_path

PIL_FORMAT = {
    "png": "PNG", "jpg": "JPEG", "webp": "WEBP", "gif": "GIF",
    "bmp": "BMP", "tiff": "TIFF", "heic": "HEIF", "avif": "AVIF",
}
# Formats that can hold an animation when the source has several frames.
ANIMATED = {"gif", "webp", "png"}
_NO_ALPHA = {"jpg", "bmp"}

_heif_registered = False


def _register_heif() -> bool:
    global _heif_registered
    if not _heif_registered and backends.has_module("pillow_heif"):
        import pillow_heif

        pillow_heif.register_heif_opener()
        _heif_registered = True
    return _heif_registered


def _avif_via_cli(src: Path, dst: Path, decode: bool) -> None:
    """AVIF encode/decode when Pillow lacks AVIF: avifenc/avifdec, then ffmpeg."""
    tool = "avifdec" if decode else "avifenc"
    if backends.which(tool):
        cmd = [tool, str(src), str(dst)] if decode else [tool, "-q", "80", str(src), str(dst)]
    elif backends.which("ffmpeg"):
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src)]
        if not decode:
            encoder = backends.first_encoder("libaom-av1", "libsvtav1", "librav1e")
            if not encoder:
                raise BackendMissing("AVIF encoder", backends.HINTS["avifenc"])
            cmd += ["-frames:v", "1", "-c:v", encoder, "-still-picture", "1", "-crf", "30"]
            if encoder == "libaom-av1":
                cmd += ["-cpu-used", "6"]
        cmd.append(str(dst))
    else:
        raise BackendMissing("avifenc", backends.HINTS["avifenc"])
    proc = procs.run(cmd)
    if proc.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
        raise RingConvertError(f"AVIF conversion failed: {proc.stderr.strip()[-300:]}")


# SVG drawings have no pixels of their own: small ones are drawn at least this big,
# huge ones at most that big (8192 x 8192 already takes 256 MB).
SVG_MIN_SIDE = 1024
SVG_MAX_SIDE = 8192
RAW_NOTE = "The camera's own JPEG inside the RAW file was used"


def _loaded(path: Path):
    from PIL import Image

    img = Image.open(path)
    img.load()
    return img


def _svg_size(svg: Path) -> float:
    """The longer side in pixels of a file rsvg-convert wrote."""
    with open(svg, encoding="utf-8", errors="replace") as fh:
        head = fh.read(2000)
    sides = re.findall(r'\b(?:width|height)="([\d.]+)', head)[:2]
    return max(map(float, sides), default=0)


def _open_svg(path: Path):
    exe = backends.require_program("rsvg-convert")
    with tempfile.TemporaryDirectory(prefix="ringconvert-") as tmp:

        def draw(fmt: str, *options: str) -> Path:
            out = Path(tmp) / f"drawing.{fmt}"
            proc = procs.run([exe, *options, "-f", fmt, "-o", str(out), str(path.absolute())])
            if proc.returncode != 0:
                raise RingConvertError(f"Can't open {path.name}: {proc.stderr.strip()[-300:]}")
            return out

        # Ask for the size first: drawing a poster in full could take all the memory.
        size = _svg_size(draw("svg"))
        side = str(min(max(size, SVG_MIN_SIDE), SVG_MAX_SIDE))
        fit = () if side == str(size) else ("-w", side, "-h", side, "--keep-aspect-ratio")
        return _loaded(draw("png", *fit))


def _open_jxl(path: Path):
    exe = backends.require_program("djxl")
    with tempfile.TemporaryDirectory(prefix="ringconvert-") as tmp:
        png = Path(tmp) / "decoded.png"
        proc = procs.run([exe, str(path.absolute()), str(png)])
        if proc.returncode != 0:
            raise RingConvertError(f"Can't open {path.name}: {proc.stderr.strip()[-300:]}")
        return _loaded(png)


def _open_raw(path: Path):
    """The biggest JPEG the camera stored in a RAW file, with the RAW's orientation."""
    exe = backends.require_program("exiftool")
    with tempfile.TemporaryDirectory(prefix="ringconvert-") as tmp:
        procs.run([exe, "-q", "-b", "-JpgFromRaw", "-PreviewImage", "-OtherImage",
                   "-W", f"{tmp}/%t.%s", "--", str(path)])
        found = sorted(Path(tmp).iterdir(), key=lambda p: p.stat().st_size)
        if not found:
            raise RingConvertError(f"{path.name} has no JPEG inside that RingConvert could use")
        img = _loaded(found[-1])
    turned = procs.run([exe, "-n", "-s3", "-Orientation", "--", str(path)]).stdout.strip()
    if turned.isdigit():
        img.getexif()[0x0112] = int(turned)
    return img


_OPENERS = {"svg": _open_svg, "jxl": _open_jxl, "raw": _open_raw}


def open_image(path: Path):
    """Open any supported image with Pillow (frames and EXIF left intact)."""
    Image = backends.require_module("PIL.Image")
    opener = _OPENERS.get(detect(path).format)
    if opener:
        return opener(path)
    suffix = path.suffix.lower()
    if suffix == ".avif" and not backends.pillow_supports_avif():
        with tempfile.TemporaryDirectory(prefix="ringconvert-") as tmp:
            png = Path(tmp) / "decoded.png"
            _avif_via_cli(path, png, decode=True)
            img = Image.open(png)
            img.load()
            return img
    heif_ok = _register_heif()
    try:
        img = Image.open(path)
        img.load()
    except Exception as exc:
        if suffix in (".heic", ".heif") and not heif_ok:
            raise BackendMissing("pillow_heif", backends.HINTS["pillow_heif"]) from exc
        raise RingConvertError(f"Can't open {path.name}: {exc}") from exc
    return img


@dataclass
class Animation:
    frames: list  # complete RGBA pictures
    durations: list[int]  # ms
    loop: int = 0


def animation(img) -> Animation | None:
    """The frames of an animated image; None for a still one.

    Several pictures in one file aren't always an animation: TIFF pages (see
    `pages`), the extra picture phones add to a JPEG (MPO), icon sizes, layers.
    """
    from PIL import ImageSequence

    if getattr(img, "n_frames", 1) < 2 or img.format not in ("GIF", "PNG", "WEBP", "AVIF"):
        return None
    frames, durations = [], []
    for frame in ImageSequence.Iterator(img):
        durations.append(frame.info.get("duration", 100))
        frames.append(frame.convert("RGBA"))
    img.seek(0)
    return Animation(frames, durations, img.info.get("loop", 0))


def pages(img) -> list:
    """Every page of a TIFF; any other image is one page."""
    if img.format != "TIFF" or getattr(img, "n_frames", 1) < 2:
        return [img]
    result = []
    for i in range(img.n_frames):
        img.seek(i)
        result.append(img.copy())
    img.seek(0)
    return result


def _upright(img):
    """Apply EXIF orientation to a still image."""
    from PIL import ImageOps

    if getattr(img, "is_animated", False) and img.format in ("GIF", "PNG", "WEBP", "AVIF"):
        return img
    return ImageOps.exif_transpose(img)


def _flatten(img, background=(255, 255, 255)):
    """RGB copy of `img`, compositing any transparency onto `background`."""
    from PIL import Image

    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        base = Image.new("RGB", rgba.size, background)
        base.paste(rgba, mask=rgba.getchannel("A"))
        return base
    return img.convert("RGB")


def _prepare(img, fmt: str):
    """Convert the pixel mode to something `fmt` can store."""
    if fmt in _NO_ALPHA:
        return _flatten(img)
    if fmt == "gif":
        # Pillow's GIF writer builds the palette (and transparency) itself.
        return img if img.mode in ("P", "L", "RGB", "RGBA") else img.convert("RGBA")
    if fmt in ("heic", "avif", "webp"):
        return img.convert("RGBA") if "A" in img.getbands() or "transparency" in img.info else img.convert("RGB")
    if img.mode in ("I;16", "I", "F") and fmt != "tiff":
        return img.convert("RGB")
    if img.mode == "CMYK" and fmt != "tiff":
        return img.convert("RGB")
    return img


def save_image(img, dst: Path, fmt: str, *, quality: int = 92, keep_metadata: bool = True,
               optimize: bool = False, frames: Animation | None = None) -> None:
    """Save a Pillow image as `fmt` (our canonical extension) at `dst`.
    `frames` are written instead where `fmt` can hold an animation."""
    fmt = fmt.lower()
    kwargs: dict = {}
    if keep_metadata:
        icc = img.info.get("icc_profile")
        if icc and fmt not in ("gif", "bmp"):
            kwargs["icc_profile"] = icc
        if fmt in ("jpg", "png", "webp", "tiff", "heic", "avif"):
            exif = img.getexif()
            if exif:
                kwargs["exif"] = exif.tobytes()
    if fmt in ("jpg", "webp", "heic", "avif"):
        kwargs["quality"] = quality
    if fmt == "jpg":
        kwargs["optimize"] = True
        if quality >= 90:
            kwargs["subsampling"] = 0
    if fmt == "png" and optimize:
        kwargs["optimize"] = True
    if fmt == "tiff":
        kwargs["compression"] = "tiff_lzw"

    if fmt == "heic" and not _register_heif():
        raise BackendMissing("pillow_heif", backends.HINTS["pillow_heif"])

    if fmt == "avif" and not backends.pillow_supports_avif():
        with tempfile.TemporaryDirectory(prefix="ringconvert-") as tmp:
            png = Path(tmp) / "src.png"
            _prepare(img, "png").save(png, "PNG")
            _avif_via_cli(png, dst, decode=False)
        return

    if frames and fmt in ANIMATED:
        first, *rest = (_prepare(frame, fmt) for frame in frames.frames)
        first.save(dst, PIL_FORMAT[fmt], save_all=True, append_images=rest,
                   duration=frames.durations, loop=frames.loop, **kwargs)
    else:
        _prepare(img, fmt).save(dst, PIL_FORMAT[fmt], **kwargs)


ONE_FRAME_NOTE = "Only the first frame of the animation was used"


def convert(src: Path, fmt: str) -> Result:
    result = Result()
    img = open_image(src)
    moving = animation(img)
    if moving and fmt not in ANIMATED:
        result.notes.append(ONE_FRAME_NOTE)
    if detect(src).format == "raw":
        result.notes.append(RAW_NOTE)
    stills = pages(img)
    try:
        for i, page in enumerate(stills):
            procs.check()
            suffix = f" {i + 1}" if len(stills) > 1 else ""
            result.outputs.append(output_path(src, fmt, suffix, result))
            save_image(_upright(page), result.outputs[-1], fmt, frames=moving,
                       quality=settings.load().image_quality)
    except BaseException:
        discard(*result.outputs)
        raise
    return result


def pdf_bytes(src: Path) -> bytes:
    """`src` as a PDF, losslessly with img2pdf where the format allows."""
    if detect(src).format == "svg":
        return _svg_pdf(src)
    img2pdf = backends.require_module("img2pdf")
    img = open_image(src)
    source = src
    with tempfile.TemporaryDirectory(prefix="ringconvert-") as tmp:
        # img2pdf embeds JPEG/PNG/TIFF bytes as-is, but rejects alpha and
        # formats it can't parse; re-encode those as lossless PNG first.
        needs_png = (
            src.suffix.lower() not in (".jpg", ".jpeg", ".png", ".tif", ".tiff")
            or "A" in img.getbands()
            or "transparency" in img.info
            or img.mode not in ("RGB", "L", "1", "P", "CMYK")
        )
        if needs_png:
            source = Path(tmp) / "page.png"
            _flatten(_upright(img)).save(source, "PNG")
        return img2pdf.convert(str(source), rotation=img2pdf.Rotation.ifvalid)


def _svg_pdf(src: Path) -> bytes:
    """Drawings stay drawings: sharp at any size."""
    exe = backends.require_program("rsvg-convert")
    with tempfile.TemporaryDirectory(prefix="ringconvert-") as tmp:
        page = Path(tmp) / "page.pdf"
        proc = procs.run([exe, "-f", "pdf", "-o", str(page), str(src.absolute())])
        if proc.returncode != 0:
            raise RingConvertError(f"Can't open {src.name}: {proc.stderr.strip()[-300:]}")
        return page.read_bytes()


def to_pdf(src: Path) -> Result:
    result = Result()
    dst = output_path(src, "pdf", result=result)
    try:
        dst.write_bytes(pdf_bytes(src))
    except BaseException:
        discard(dst)
        raise
    result.outputs.append(dst)
    return result


def to_docx(srcs: list[Path], dst: Path) -> None:
    """Write a DOCX with each image on its own page, scaled to fit."""
    docx = backends.require_module("docx")
    from docx.enum.section import WD_ORIENT
    from docx.shared import Emu

    document = docx.Document()
    section = document.sections[0]
    with tempfile.TemporaryDirectory(prefix="ringconvert-") as tmp:
        for i, page in enumerate(page for src in srcs for page in pages(open_image(src))):
            img = _upright(page)
            w, h = img.size
            if i == 0 and w > h:
                section.orientation = WD_ORIENT.LANDSCAPE
                section.page_width, section.page_height = section.page_height, section.page_width
            avail_w = section.page_width - section.left_margin - section.right_margin
            avail_h = section.page_height - section.top_margin - section.bottom_margin
            scale = min(avail_w / w, avail_h / h)
            png = Path(tmp) / f"{i}.png"
            if img.mode not in ("RGB", "RGBA", "L"):
                img = img.convert("RGBA")
            img.save(png, "PNG")
            if i:
                document.add_page_break()
            document.add_picture(str(png), width=Emu(int(w * scale)), height=Emu(int(h * scale)))
    document.save(dst)


def image_to_docx(src: Path) -> Result:
    result = Result()
    dst = output_path(src, "docx", result=result)
    try:
        to_docx([src], dst)
    except BaseException:
        discard(dst)
        raise
    result.outputs.append(dst)
    return result
