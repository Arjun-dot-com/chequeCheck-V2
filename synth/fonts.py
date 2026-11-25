"""Font discovery/loading for the synthetic generator (with graceful fallbacks)."""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .download_fonts import family_slug

LOGGER = logging.getLogger(__name__)

FontT = ImageFont.FreeTypeFont | ImageFont.ImageFont


@lru_cache(maxsize=512)
def load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    """Load (and cache per process) a TrueType/OpenType font at a pixel size."""
    return ImageFont.truetype(path, size=max(4, int(size)))


def try_load(path: str | Path, size: int = 20) -> ImageFont.FreeTypeFont | None:
    try:
        return load_font(str(path), size)
    except OSError:
        return None


def _render(font: FontT, ch: str) -> np.ndarray:
    img = Image.new("L", (160, 160), 0)
    ImageDraw.Draw(img).text((20, 20), ch, font=font, fill=255)
    return np.asarray(img)


def has_glyph(path: str, ch: str) -> bool:
    """True if ``ch`` renders differently from a guaranteed-missing codepoint (.notdef)."""
    font = try_load(path, 48)
    if font is None:
        return False
    rendered = _render(font, ch)
    return rendered.any() and not np.array_equal(rendered, _render(font, "\U0010fffd"))


def resolve_path(p: str, fonts_dir: Path) -> str:
    path = Path(p)
    if path.is_absolute() or path.drive:
        return str(path)
    local = fonts_dir / path
    return str(local) if local.exists() else p  # bare names (DejaVuSans.ttf) resolve via FreeType


def available_handwriting(families: list[str], fonts_dir: Path) -> dict[str, str]:
    """family -> font path for every configured handwriting font that loads."""
    found: dict[str, str] = {}
    for fam in families:
        path = fonts_dir / "handwriting" / f"{family_slug(fam)}.ttf"
        if path.is_file() and try_load(path) is not None:
            found[fam] = str(path)
        else:
            LOGGER.warning("handwriting font %r missing at %s — skipped", fam, path)
    return found


def available_printed_pairs(pairs: list[list[str]], fonts_dir: Path) -> list[tuple[str, str]]:
    ok: list[tuple[str, str]] = []
    for reg, bold in pairs:
        r, b = resolve_path(reg, fonts_dir), resolve_path(bold, fonts_dir)
        if try_load(r) is not None and try_load(b) is not None:
            ok.append((r, b))
    return ok


def first_with_glyph(candidates: list[str], ch: str, fonts_dir: Path) -> str | None:
    for c in candidates:
        p = resolve_path(c, fonts_dir)
        if has_glyph(p, ch):
            return p
    return None


def first_loadable(candidates: list[str], fonts_dir: Path) -> str | None:
    for c in candidates:
        p = resolve_path(c, fonts_dir)
        if try_load(p) is not None:
            return p
    return None
