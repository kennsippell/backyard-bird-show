from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

WIDTH = 1920
HEIGHT = 1080
PAPER = "#f3ecda"
INK = "#2e241c"
MUTED = "#5f5246"
ORNAMENT = "#a3927b"

FONT_DIR = Path(__file__).parent / "fonts"

# Right-hand text column.
COLUMN_LEFT = 1170
COLUMN_RIGHT = 1810
COLUMN_CENTER = (COLUMN_LEFT + COLUMN_RIGHT) // 2
DIVIDER_X = 1068
LEFT_CENTER = DIVIDER_X // 2


@dataclass(frozen=True)
class SpeciesCard:
    common_name: str
    scientific_name: str
    portrait_path: Path
    cues: str
    last_heard: datetime
    calls: int
    daily_counts: dict[date, int]


@lru_cache(maxsize=None)
def _font(size: int, style: str = "Regular") -> ImageFont.FreeTypeFont:
    """Bundled Libre Baskerville (SIL OFL); style is Regular, Italic or SemiBold."""
    filename = "LibreBaskerville-Italic.ttf" if style == "Italic" else "LibreBaskerville.ttf"
    font = ImageFont.truetype(str(FONT_DIR / filename), size=size)
    font.set_variation_by_axes([600 if style == "SemiBold" else 400])
    return font


def _cue_lines(text: str) -> list[str]:
    """Split model text into cues, dropping intro lines and list markers."""
    cues = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:[-•*]|\d+[.)])\s*", "", line).strip().strip("*").strip()
        if line and not line.endswith(":"):
            cues.append(line)
    return cues


def _cue_paragraph(text: str) -> str:
    sentences = []
    for cue in _cue_lines(text)[:3]:
        sentences.append(cue if cue.endswith((".", "!", "?")) else cue + ".")
    return " ".join(sentences) or "Identification cues unavailable; check a local field guide."


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and draw.textlength(candidate, font=font) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def _tracked_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, tracking: float) -> float:
    return draw.textlength(text, font=font) + tracking * max(len(text) - 1, 0)


def _draw_centered(
    draw: ImageDraw.ImageDraw,
    text: str,
    y: float,
    font: ImageFont.FreeTypeFont,
    fill: str = INK,
    center_x: float = COLUMN_CENTER,
    tracking: float = 0,
) -> None:
    """Draw text horizontally centred on center_x with its top at y, with optional letter-spacing."""
    x = center_x - _tracked_width(draw, text, font, tracking) / 2
    if not tracking:
        draw.text((x, y), text, font=font, fill=fill)
        return
    for char in text:
        draw.text((x, y), char, font=font, fill=fill)
        x += draw.textlength(char, font=font) + tracking


def _flourish(draw: ImageDraw.ImageDraw, y: float, half_width: int = 175, center_x: float = COLUMN_CENTER) -> None:
    """A thin rule with a small diamond and curls at its centre."""
    gap = 26
    draw.line((center_x - half_width, y, center_x - gap, y), fill=ORNAMENT, width=2)
    draw.line((center_x + gap, y, center_x + half_width, y), fill=ORNAMENT, width=2)
    for side in (-1, 1):
        tip = center_x + side * half_width
        draw.polygon([(tip, y), (tip - side * 9, y - 4), (tip - side * 9, y + 4)], fill=ORNAMENT)
        cx = center_x + side * 15
        start, end = (0, 180) if side > 0 else (180, 360)
        draw.arc((cx - 8, y - 9, cx + 8, y + 1), start, end, fill=ORNAMENT, width=2)
    draw.polygon([(center_x, y - 6), (center_x + 6, y), (center_x, y + 6), (center_x - 6, y)], fill=ORNAMENT)


def _vine(draw: ImageDraw.ImageDraw, x: int, top: int, bottom: int) -> None:
    """Vertical botanical divider: a stem with alternating leaves."""
    draw.line((x, top, x, bottom), fill=ORNAMENT, width=2)
    for index, y in enumerate(range(top + 24, bottom - 18, 21)):
        side = -1 if index % 2 else 1
        # short stalk from the stem, then an almond-shaped leaf angled upward
        base = (x + side * 5, y - 4)
        draw.line(((x, y), base), fill=ORNAMENT, width=2)
        scale = (1.0, 0.85, 0.95, 0.8)[index % 4]
        length, rise, bulge = 22 * scale, 15 * scale, 6 * scale
        upper = [
            (base[0] + side * length * t, base[1] - rise * t - bulge * math.sin(math.pi * t))
            for t in (i / 10 for i in range(11))
        ]
        lower = [
            (base[0] + side * length * t, base[1] - rise * t + bulge * math.sin(math.pi * t))
            for t in (i / 10 for i in range(9, 0, -1))
        ]
        draw.polygon(upper + lower, outline=ORNAMENT, width=2)
        draw.line((base, (base[0] + side * length * 0.8, base[1] - rise * 0.8)), fill=ORNAMENT, width=1)
    for y in (top, bottom):
        draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=ORNAMENT)


def _paper(size: tuple[int, int]) -> Image.Image:
    """Warm paper with a faint vignette."""
    width, height = size
    small = (width // 8, height // 8)
    shade = Image.new("L", small, 0)
    ImageDraw.Draw(shade).ellipse((-small[0] // 5, -small[1] // 5, small[0] * 6 // 5, small[1] * 6 // 5), fill=255)
    shade = shade.filter(ImageFilter.GaussianBlur(10)).resize(size, Image.Resampling.BILINEAR)
    return Image.composite(Image.new("RGB", size, PAPER), Image.new("RGB", size, "#e4d8bf"), shade)


def _whiten_background(image: Image.Image) -> Image.Image:
    """Scale channels so the image's border colour becomes white; multiplying then leaves the card's paper showing."""
    border = 12
    strips = [
        image.crop((0, 0, image.width, border)),
        image.crop((0, image.height - border, image.width, image.height)),
        image.crop((0, 0, border, image.height)),
        image.crop((image.width - border, 0, image.width, image.height)),
    ]
    channels = []
    for index, band in enumerate(image.split()):
        histogram = [sum(counts) for counts in zip(*(strip.getchannel(index).histogram() for strip in strips))]
        target, seen, background = sum(histogram) * 0.6, 0, 255
        for value, count in enumerate(histogram):
            seen += count
            if seen >= target:
                background = max(value, 1)
                break
        channels.append(band.point(lambda v, bg=background: min(255, round(v * 255 / bg))))
    return Image.merge("RGB", channels)


def _blend_onto(canvas: Image.Image, image: Image.Image, xy: tuple[int, int], feather: int) -> None:
    """Multiply image onto the paper with feathered edges so it reads as painted on the card."""
    x, y = xy
    region = canvas.crop((x, y, x + image.width, y + image.height))
    mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(mask).rectangle((feather, feather, image.width - feather, image.height - feather), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(feather / 2))
    canvas.paste(Image.composite(ImageChops.multiply(region, _whiten_background(image)), region, mask), (x, y))


def _fit_name(draw: ImageDraw.ImageDraw, name: str, width: int) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    """Largest size that fits in two lines; very long names fall back to three smaller lines."""
    for max_lines, sizes in ((2, range(81, 53, -3)), (3, range(60, 32, -3))):
        for size in sizes:
            font = _font(size)
            lines = _wrap(draw, name, font, width - 30)
            if len(lines) <= max_lines and all(_tracked_width(draw, line, font, 1) <= width for line in lines):
                return font, lines
    font = _font(34)
    return font, _wrap(draw, name, font, width)


def _when(last_heard: datetime, today: date) -> str:
    clock = last_heard.strftime("%-I:%M %p")
    if last_heard.date() == today:
        return f"Today at {clock}"
    if last_heard.date() == today - timedelta(days=1):
        return f"Yesterday at {clock}"
    return f"{last_heard.strftime('%a, %b %-d')} at {clock}"


def _label_value(draw: ImageDraw.ImageDraw, xy: tuple[float, float], label: str, value: str) -> None:
    x, y = xy
    label_font = _font(25, "SemiBold")
    draw.text((x, y), label, font=label_font, fill=INK)
    draw.text((x + draw.textlength(label + " ", font=label_font), y), value, font=_font(26), fill=INK)


def render_species_card(
    card: SpeciesCard,
    output_path: Path,
    site_name: str,
    display_address: str,
    timezone: ZoneInfo,
    days: list[date],
    today: date | None = None,
) -> None:
    """today (the run date, for "Today"/"Yesterday" wording) defaults to the day after the window."""
    today = today or days[-1] + timedelta(days=1)
    canvas = _paper((WIDTH, HEIGHT))
    with Image.open(card.portrait_path) as source:
        portrait = ImageOps.contain(source.convert("RGB"), (900, 880), Image.Resampling.LANCZOS)
    _blend_onto(
        canvas,
        portrait,
        (LEFT_CENTER - portrait.width // 2, 112 + (880 - portrait.height) // 2),
        feather=max(portrait.size) // 9,
    )
    draw = ImageDraw.Draw(canvas)
    _vine(draw, DIVIDER_X, 52, HEIGHT - 52)

    # Title and site footer live in the left pane, above and below the portrait.
    _draw_centered(draw, "BACKYARD BIRD LOG", 44, _font(30), center_x=LEFT_CENTER, tracking=2)
    _flourish(draw, 100, half_width=110, center_x=LEFT_CENTER)
    footer = f"{site_name}  •  {display_address}".upper()
    footer_size = 20
    while _tracked_width(draw, footer, _font(footer_size), 1) > 940 and footer_size > 13:
        footer_size -= 1
    footer_font = _font(footer_size)
    _flourish(draw, HEIGHT - 92, half_width=110, center_x=LEFT_CENTER)
    _draw_centered(draw, footer, HEIGHT - 72, footer_font, fill=MUTED, center_x=LEFT_CENTER, tracking=1)

    # Lay the column out on its own layer first so it can be centred vertically.
    column = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    col = ImageDraw.Draw(column)
    text_left = COLUMN_LEFT + 15
    y = 0.0
    name_font, name_lines = _fit_name(col, card.common_name.upper(), COLUMN_RIGHT - COLUMN_LEFT)
    for line in name_lines:
        _draw_centered(col, line, y, name_font, tracking=1)
        y += name_font.size * 1.12
    _draw_centered(col, card.scientific_name, y + 6, _font(37, "Italic"))
    y += 92
    _flourish(col, y)
    y += 34

    _draw_centered(col, "FIELD IDENTIFICATION", y, _font(29, "SemiBold"), tracking=1)
    y += 52
    body_font = _font(26)
    body = _wrap(col, _cue_paragraph(card.cues), body_font, COLUMN_RIGHT - COLUMN_LEFT - 30)
    if len(body) > 7:
        body = body[:7]
        body[-1] = body[-1].rstrip(".,; ") + "…"
    for line in body:
        col.text((text_left, y), line, font=body_font, fill=INK)
        y += 37
    y += 34
    _flourish(col, y)
    y += 34

    _draw_centered(col, "14-DAY SIGHTING RECORD", y, _font(29, "SemiBold"), tracking=1)
    y += 52
    heard_days = sum(1 for day in days if card.daily_counts.get(day, 0) > 0)
    _label_value(col, (text_left, y), "LAST HEARD:", _when(card.last_heard.astimezone(timezone), today))
    y += 44
    _label_value(col, (text_left, y), "DAYS HEARD:", f"{heard_days} of the last {len(days)} days")
    y += 60
    radius, spacing = 11, 44
    start = COLUMN_CENTER - spacing * (len(days) - 1) / 2
    for index, day in enumerate(days):
        cx = start + index * spacing
        box = (cx - radius, y - radius, cx + radius, y + radius)
        if card.daily_counts.get(day, 0) > 0:
            col.ellipse(box, fill=INK)
        else:
            col.ellipse(box, outline=INK, width=2)
    y += 20
    _draw_centered(col, f"Last {len(days)} Days Activity", y, _font(21), fill=MUTED)
    y += 46
    _label_value(col, (text_left, y), "TOTAL DETECTIONS:", f"{card.calls} call{'' if card.calls == 1 else 's'} logged")
    y += 40

    # Centre the column vertically on the card.
    top = max(40.0, (HEIGHT - y) / 2)
    canvas.paste(column, (0, round(top)), column)
    _save_image(canvas, output_path)


def render_quiet_card(
    scene_path: Path,
    output_path: Path,
    site_name: str,
    display_address: str,
) -> None:
    canvas = _paper((WIDTH, HEIGHT))
    with Image.open(scene_path) as source:
        scene = ImageOps.fit(source.convert("RGB"), (WIDTH - 120, 760), method=Image.Resampling.LANCZOS)
    _blend_onto(canvas, scene, (60, 50), feather=60)

    draw = ImageDraw.Draw(canvas)
    center = WIDTH // 2
    _draw_centered(draw, "A QUIET BACKYARD", 818, _font(54), center_x=center, tracking=2)
    _flourish(draw, 912, half_width=200, center_x=center)
    _draw_centered(
        draw, "No qualifying bird detections in the past 14 days.", 930, _font(29, "Italic"), fill=MUTED, center_x=center
    )
    _draw_centered(
        draw, f"{site_name}  •  {display_address}".upper(), HEIGHT - 72, _font(20), fill=MUTED, center_x=center, tracking=1
    )
    _save_image(canvas, output_path)


# Collage grid area and limits.
COLLAGE_TOP = 150
COLLAGE_BOTTOM = HEIGHT - 110
COLLAGE_SIDE = 70
COLLAGE_MIN_CELL = 150  # below this a portrait and its name stop being legible
# Label band under each portrait (two name lines + "N of 14 days"), as a fraction of the cell.
COLLAGE_LABEL_RATIO = 0.42


def _collage_grid(count: int) -> tuple[int, int, int]:
    """Columns, rows and square cell size that make the cells as large as possible."""
    width = WIDTH - 2 * COLLAGE_SIDE
    height = COLLAGE_BOTTOM - COLLAGE_TOP
    best = (1, count, 0)
    for columns in range(1, count + 1):
        rows = math.ceil(count / columns)
        # Each cell is a square portrait plus the label band beneath it.
        cell = int(min(width / columns, height / rows / (1 + COLLAGE_LABEL_RATIO)))
        if cell > best[2]:
            best = (columns, rows, cell)
    return best


def render_collage(
    cards: list[SpeciesCard],
    output_path: Path,
    site_name: str,
    display_address: str,
    days: list[date],
) -> None:
    """One card showing every species of the window, using their cached portraits."""
    canvas = _paper((WIDTH, HEIGHT))
    draw = ImageDraw.Draw(canvas)
    center = WIDTH // 2

    def days_heard(card: SpeciesCard) -> int:
        return sum(1 for day in days if card.daily_counts.get(day, 0) > 0)

    ordered = sorted(cards, key=lambda card: (-days_heard(card), card.common_name.casefold()))
    # Show as many as stay legible; the rest are summarised in the subtitle.
    shown = ordered
    while len(shown) > 1 and _collage_grid(len(shown))[2] < COLLAGE_MIN_CELL:
        shown = shown[:-1]
    hidden = len(ordered) - len(shown)

    _draw_centered(draw, f"BIRDS OF THE LAST {len(days)} DAYS", 40, _font(46), center_x=center, tracking=2)
    _flourish(draw, 108, half_width=200, center_x=center)
    subtitle = f"{len(ordered)} species heard"
    if hidden:
        subtitle += f"; showing the {len(shown)} heard most often, + {hidden} more"
    _draw_centered(draw, subtitle, 118, _font(24, "Italic"), fill=MUTED, center_x=center)

    columns, rows, cell = _collage_grid(len(shown))
    row_height = cell * (1 + COLLAGE_LABEL_RATIO)
    grid_top = COLLAGE_TOP + ((COLLAGE_BOTTOM - COLLAGE_TOP) - rows * row_height) / 2
    name_size = max(15, min(28, cell // 10))
    name_font, note_font = _font(name_size), _font(max(13, name_size - 5), "Italic")
    for index, card in enumerate(shown):
        row, column = divmod(index, columns)
        in_row = min(columns, len(shown) - row * columns)  # centre a short last row
        row_left = center - in_row * cell / 2
        cell_x = row_left + column * cell
        cell_y = grid_top + row * row_height
        with Image.open(card.portrait_path) as source:
            size = int(cell * 0.92)
            portrait = ImageOps.contain(source.convert("RGB"), (size, size), Image.Resampling.LANCZOS)
        _blend_onto(
            canvas,
            portrait,
            (round(cell_x + (cell - portrait.width) / 2), round(cell_y + (cell - portrait.height) / 2)),
            feather=max(portrait.size) // 9,
        )
        label_center = cell_x + cell / 2
        y = cell_y + cell + 4
        for line in _wrap(draw, card.common_name, name_font, int(cell * 0.95))[:2]:
            _draw_centered(draw, line, y, name_font, center_x=label_center)
            y += name_size * 1.15
        heard = days_heard(card)
        _draw_centered(
            draw, f"{heard} of {len(days)} day{'' if heard == 1 else 's'}", y + 2, note_font,
            fill=MUTED, center_x=label_center,
        )

    _flourish(draw, HEIGHT - 82, half_width=110, center_x=center)
    _draw_centered(
        draw, f"{site_name}  •  {display_address}".upper(), HEIGHT - 62, _font(20), fill=MUTED, center_x=center, tracking=1
    )
    _save_image(canvas, output_path)


def _save_image(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rgb = image.convert("RGB")
    temp = path.with_suffix(".tmp.png")
    rgb.save(temp, format="PNG", optimize=True)
    temp.replace(path)
