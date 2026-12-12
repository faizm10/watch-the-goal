"""Shared, local PNG artwork for the player and FFmpeg compositor."""

from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

TITLE_SECONDS = 2
REEL_TITLE_SECONDS = 1.8
END_SECONDS = 3
FADE_SECONDS = 0.25  # dip to black between recap segments
# A caption slides in from the left and fades, shortly after its clip starts.
CAPTION_IN, CAPTION_EASE, CAPTION_HOLD = 0.4, 0.35, 4.0
KINDS = ("title", "reel-title", "board", "caption", "end")
FONT = Path(__file__).parent / "assets" / "Barlow-SemiBold.ttf"


def clean_text(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"Use at most {limit} characters.")
    return " ".join(value.split())


def board_text(details):
    teams = "  /  ".join(t for t in (details.get("home"), details.get("away")) if t)
    return "    ".join(t for t in (teams, details.get("score")) if t)


def caption_window(duration: float) -> tuple[float, float]:
    """When a clip's caption is fully shown: (start, end) in seconds into the clip."""
    a = min(CAPTION_IN, duration * 0.2)
    b = min(duration - CAPTION_EASE - 0.2, a + CAPTION_EASE + CAPTION_HOLD)
    return a, max(b, a + CAPTION_EASE)


def _font(draw, text, size, max_width):
    font = ImageFont.truetype(str(FONT), size)
    width = draw.textlength(text, font=font)
    if width > max_width:
        font = ImageFont.truetype(str(FONT), max(1, int(size * max_width / width)))
    return font


@lru_cache(maxsize=32)
def artwork(kind: str, size: tuple[int, int], text: str) -> bytes:
    w, h = size
    card = kind in ("title", "end")
    image = Image.new("RGBA", size, "#101e1a" if card else (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    unit = min(w, h)
    margin, pad = round(unit * .045), round(unit * .018)
    max_width = w - 2 * (margin + pad)
    if card:
        font = _font(draw, text, round(unit * .096), max_width)
        y = h // 2
        if kind == "end":
            small = _font(draw, "Thanks for watching", round(unit * .036), max_width)
            draw.text((margin, y + unit * .1), "Thanks for watching", font=small, anchor="lm", fill="#9aa7a0")
        draw.rectangle((margin, y - unit * .09, margin + unit * .088, y - unit * .082), fill="#42de93")
        draw.text((margin, y), text, font=font, anchor="lm", fill="#f4f6ef")
    elif kind == "caption" and text:
        # A lower third, clear of the phone apps' buttons along the bottom of portrait video.
        font = _font(draw, text, round(unit * .052), max_width - pad)
        bottom = h - round(h * (.17 if h > w else .08))
        top = bottom - round(unit * .092)
        right = margin + 3 * pad + draw.textlength(text, font=font)
        draw.rounded_rectangle((margin, top, right, bottom), radius=10, fill="#101e1a")
        draw.rectangle((margin, top + 9, margin + 6, bottom - 9), fill="#42de93")
        draw.text((margin + 2 * pad, (top + bottom) / 2), text, font=font, anchor="lm", fill="#f4f6ef")
    elif text:
        action = kind == "reel-title"
        font = _font(draw, text, round(unit * (.054 if action else .036)), max_width)
        right = margin + 2 * pad + draw.textlength(text, font=font)
        top = round(h * .15) if action else margin
        bottom = top + round(unit * (.088 if action else .066))
        draw.rounded_rectangle((margin, top, right, bottom), radius=8, fill="#101e1a")
        draw.rectangle((margin, top + 7, margin + 4, bottom - 7), fill="#42de93")
        draw.text((margin + pad, (top + bottom) / 2), text, font=font, anchor="lm", fill="#f4f6ef")
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def kinetic(text: str, size: tuple[int, int], scale: float = 1.0) -> bytes:
    """A transparent title plate. ``scale`` is the punch (1 = full size).

    The exporter draws one plate and scales it over the first ~0.3 s.
    """
    w, h = size
    image = Image.new("RGBA", (max(1, w), max(1, h)), (0, 0, 0, 0))
    text = " ".join(str(text or "").split())
    if text and scale > 0:
        draw = ImageDraw.Draw(image)
        unit = min(w, h) * max(0.2, min(1.0, float(scale)))
        font = _font(draw, text, max(1, round(unit * 0.11)), int(w * 0.86))
        x, y = w / 2, h * 0.62
        draw.text((x + 2, y + 3), text, font=font, anchor="mm", fill=(0, 0, 0, 150))
        draw.text((x, y), text, font=font, anchor="mm", fill=(244, 246, 239, 255))
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()
