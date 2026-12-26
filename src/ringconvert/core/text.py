# SPDX-License-Identifier: GPL-3.0-or-later
"""Annotation text in any script.

Pango picks a font per letter and handles right-to-left text, so Arabic or
Japanese come out right on images, in PDFs and in the Annotate dialog's live
preview, which all share `layout`. Without Pango, `render` falls back to one
Pillow font.
"""

from __future__ import annotations

FONT_FAMILY = "DejaVu Sans, sans-serif"


def layout(cr, text: str, size: float):
    """A Pango layout of `text`, `size` units high, for the Cairo context `cr`."""
    import gi

    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo

    result = PangoCairo.create_layout(cr)
    font = Pango.FontDescription()
    font.set_family(FONT_FAMILY)
    font.set_weight(Pango.Weight.BOLD)
    font.set_absolute_size(size * Pango.SCALE)
    result.set_font_description(font)
    result.set_text(text, -1)
    return result


def show(cr, x: float, y: float, text: str, size: float) -> None:
    """Draw `text` with its top left corner at (x, y) in the current colour."""
    from gi.repository import PangoCairo

    laid_out = layout(cr, text, size)
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, laid_out)
    cr.new_path()


def render(text: str, size: float, color: tuple[int, int, int]):
    """`text` as a transparent Pillow image, its top left corner at (0, 0)."""
    try:
        return _render_pango(text, size, color)
    except (ImportError, ValueError):  # no PyGObject, Pango or Cairo here
        return _render_pillow(text, size, color)


def _render_pango(text: str, size: float, color):
    import cairo
    from PIL import Image

    probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_A8, 1, 1))
    ink, logical = layout(probe, text, size).get_pixel_extents()
    width = max(1, ink.x + ink.width, logical.width) + 1
    height = max(1, ink.y + ink.height, logical.height) + 1
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    show(cr, 0, 0, text, size)
    surface.flush()
    # White on transparent: any channel is the coverage. Colour it ourselves.
    coverage = Image.frombuffer("RGBA", (width, height), bytes(surface.get_data()), "raw", "BGRA",
                                surface.get_stride(), 1).getchannel("A")
    img = Image.new("RGBA", (width, height), (*color, 0))
    img.putalpha(coverage)
    return img


def _render_pillow(text: str, size: float, color):
    from PIL import Image, ImageDraw

    font = _pillow_font(max(1, round(size)))
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    _x0, _y0, x1, y1 = probe.multiline_textbbox((0, 0), text, font=font)
    img = Image.new("RGBA", (max(1, int(x1) + 1), max(1, int(y1) + 1)), (*color, 0))
    ImageDraw.Draw(img).multiline_text((0, 0), text, fill=(*color, 255), font=font)
    return img


def _pillow_font(size: int):
    from PIL import ImageFont

    for name in ("DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/google-noto/NotoSans-Bold.ttf", "Cantarell-Bold.otf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)
