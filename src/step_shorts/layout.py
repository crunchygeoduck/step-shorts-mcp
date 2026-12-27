"""Output canvas layouts (9:16 / 4:5 / 1:1 / 16:9), platform safe zones, and title font selection."""

from __future__ import annotations

import functools
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageDraw, ImageFont

from .media import CAPTION_FONT_FILE, FONTS_DIR

AspectMode = Literal["9:16", "4:5", "1:1", "16:9"]


@dataclass(frozen=True)
class Layout:
    """Pixel layout for one output aspect ratio.

    Safe margins are the strictest published values for the platforms that use the shape (UI buttons,
    channel name and caption bars cover these areas). Everything we burn in stays inside them.
    """

    aspect: str
    W: int
    H: int
    safe_top: int
    safe_bottom: int
    safe_right: int
    header_top: int  # y of the logo/brand line (first header element)
    header_max_lines: int
    title_sizes: tuple[int, ...]
    title_margin_x: int
    video_center_y: int  # where letterboxed (fit) video is centred
    caption_y: int  # top of the caption block (\\an8)
    caption_font: int
    caption_chars: int  # max characters per caption line
    callout_y: int
    end_card_y: int
    intro_only_header: bool  # 16:9: show the title card for the first seconds only
    gradient_h: int  # dark gradient behind the header when video is full-bleed


LAYOUTS: dict[str, Layout] = {
    # Shorts / Reels / TikTok: ~210px top, ~320px bottom and ~120px right are covered by app UI.
    "9:16": Layout("9:16", 1080, 1920, 210, 320, 120, 222, 3, (56, 50, 44), 60, 960, 1300, 60, 20, 560, 960, False, 600),
    # Instagram/Facebook/LinkedIn feed: almost no UI overlay.
    "4:5": Layout("4:5", 1080, 1350, 60, 120, 60, 60, 2, (52, 46, 40), 60, 655, 1020, 56, 22, 330, 655, False, 400),
    "1:1": Layout("1:1", 1080, 1080, 40, 60, 40, 36, 2, (46, 40, 36), 60, 545, 860, 52, 24, 250, 545, False, 330),
    # Condensed / website edits: title card for the first 4 s, captions in the lower third.
    "16:9": Layout("16:9", 1920, 1080, 54, 54, 54, 60, 2, (60, 52, 46), 220, 540, 850, 58, 34, 190, 540, True, 360),
}


def get_layout(aspect: str | None) -> Layout:
    return LAYOUTS.get(aspect or "9:16", LAYOUTS["9:16"])


# ---------------------------------------------------------------- fonts with glyph fallback

_BOLD_INTER = FONTS_DIR / "Inter-ExtraBold.ttf"

# System fonts that cover other scripts, tried in order when Inter lacks a character.
_FALLBACK_FONTS: list[tuple[str, int]] = [
    ("C:/Windows/Fonts/segoeuib.ttf", 0),  # Latin ext, Greek, Cyrillic, Arabic, Hebrew
    ("C:/Windows/Fonts/msyhbd.ttc", 0),  # Chinese
    ("C:/Windows/Fonts/YuGothB.ttc", 0),  # Japanese
    ("C:/Windows/Fonts/malgunbd.ttf", 0),  # Korean
    ("C:/Windows/Fonts/Nirmala.ttc", 0),  # Indic
    ("C:/Windows/Fonts/LeelawUI.ttf", 0),  # Thai/Lao
    ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", 0),
    ("/System/Library/Fonts/PingFang.ttc", 0),
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf", 0),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
]


@functools.lru_cache(maxsize=32)
def _cmap(path: str, index: int) -> frozenset[int]:
    try:
        from fontTools.ttLib import TTFont

        font = TTFont(path, fontNumber=index, lazy=True)
        return frozenset(font.getBestCmap() or {})
    except Exception:
        return frozenset()


def _needs_glyph(ch: str) -> bool:
    if ch.isspace():
        return False
    cat = unicodedata.category(ch)
    return not (cat.startswith("C") or cat in ("Mn", "Me", "Sk") or ch in "\u200d\ufe0e\ufe0f")


def pick_title_font(text: str) -> tuple[str, int, str, list[str]]:
    """Choose a bold font that can draw `text`. Returns (path, index, text_to_draw, dropped_chars).

    Inter is used whenever it covers every character; otherwise the first system font covering all of
    them. Characters no installed font can draw (usually emoji — burned-in titles can't show colour
    emoji) are removed instead of rendering as empty boxes.
    """
    primary = str(_BOLD_INTER if _BOLD_INTER.is_file() else CAPTION_FONT_FILE)
    needed = {ord(c) for c in text if _needs_glyph(c)}
    candidates = [(primary, 0)] + [(p, i) for p, i in _FALLBACK_FONTS if Path(p).is_file()]
    best: tuple[str, int, set[int]] | None = None
    for path, idx in candidates:
        cmap = _cmap(path, idx)
        if not cmap:
            continue
        missing = needed - cmap
        if not missing:
            return path, idx, text, []
        if best is None or len(missing) < len(best[2]):
            best = (path, idx, missing)
    if best is None:
        return primary, 0, text, []
    path, idx, missing = best
    dropped = sorted({chr(c) for c in missing})
    cleaned = "".join(c for c in text if ord(c) not in missing)
    return path, idx, " ".join(cleaned.split()), dropped


@functools.lru_cache(maxsize=64)
def _font(path: str, index: int, size: int) -> Any:
    try:
        return ImageFont.truetype(path, size=size, index=index)
    except OSError:
        return ImageFont.load_default()


def _wrap_to_width(text: str, font: Any, max_width: int) -> list[str]:
    """Greedy word wrap by rendered pixel width (character counts overflow with wide glyphs like 'W').

    Text without spaces (Chinese/Japanese) wraps per character.
    """
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    tokens = text.split() if " " in text.strip() else list(text.strip())
    joiner = " " if " " in text.strip() else ""
    lines: list[str] = []
    current = ""
    for tok in tokens:
        cand = f"{current}{joiner}{tok}" if current else tok
        if current and probe.textlength(cand, font=font) > max_width:
            lines.append(current)
            current = tok
        else:
            current = cand
    if current:
        lines.append(current)
    return lines


def layout_title(title: str, layout: Layout | None = None) -> tuple[Any, list[str], str | None]:
    """Fit the title into the layout's max lines, shrinking the font before truncating.

    Returns (font, lines, warning).
    """
    lay = layout or LAYOUTS["9:16"]
    max_width = lay.W - 2 * lay.title_margin_x
    path, idx, text, dropped = pick_title_font(" ".join(title.split()))
    warnings: list[str] = []
    if dropped:
        warnings.append(f"Removed characters no font can draw in a burned-in title: {' '.join(dropped)}")
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    font: Any = None
    lines: list[str] = []
    for size in lay.title_sizes:
        font = _font(path, idx, size)
        lines = _wrap_to_width(text, font, max_width)
        too_wide = any(probe.textlength(ln, font=font) > max_width for ln in lines)
        if len(lines) <= lay.header_max_lines and not too_wide:
            return font, lines, ("; ".join(warnings) or None)
    if len(lines) > lay.header_max_lines:
        lines = lines[: lay.header_max_lines]
        lines[-1] = lines[-1].rstrip(".,;:") + "…"
        warnings.append(f"Title too long for {lay.header_max_lines} lines — shown as '{' '.join(lines)}'. Shorten it.")
    else:
        warnings.append("Title has a word too wide for the frame — it will be cut off at the edges. Shorten it.")
    return font, lines, "; ".join(warnings)
