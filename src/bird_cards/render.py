from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH = 1920
HEIGHT = 1080
PAPER = "#f4efdf"
INK = "#26352e"
MUTED = "#65736b"
ACCENT = "#9c6d3c"


@dataclass(frozen=True)
class SpeciesCard:
    common_name: str
    scientific_name: str
    portrait_path: Path
    cues: str
    last_heard: datetime
    calls: int
    daily_counts: dict[date, int]


def _font(size: int, bold: bool = False, italic: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    name = "DejaVuSans"
    if italic:
        name = "DejaVuSerif-Italic"
    elif bold:
        name = "DejaVuSerif-Bold"
    candidates = [
        Path("/usr/share/fonts/truetype/dejavu") / f"{name}.ttf",
        Path("/usr/share/fonts/dejavu") / f"{name}.ttf",
        Path("/usr/share/fonts/TTF") / f"{name}.ttf",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return ImageFont.truetype(str(candidate), size=size)
    return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, width: int) -> list[str]:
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


def _draw_wrapped(
    draw: ImageDraw.ImageDraw,
    text: str,
    xy: tuple[int, int],
    font: ImageFont.ImageFont,
    width: int,
    fill: str = INK,
    line_height: int = 38,
    max_lines: int = 4,
) -> int:
    x, y = xy
    lines = _wrap(draw, text, font, width)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(".,; ") + "…"
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        y += line_height
    return y


def _paste_portrait(canvas: Image.Image, portrait_path: Path) -> None:
    frame = (96, 142, 786, 940)
    ImageDraw.Draw(canvas).rounded_rectangle(frame, radius=18, fill="#e7dfcb")
    with Image.open(portrait_path) as source:
        portrait = ImageOps.contain(source.convert("RGBA"), (frame[2] - frame[0] - 36, frame[3] - frame[1] - 36))
    x = frame[0] + (frame[2] - frame[0] - portrait.width) // 2
    y = frame[1] + (frame[3] - frame[1] - portrait.height) // 2
    canvas.alpha_composite(portrait, (x, y))


def render_species_card(
    card: SpeciesCard,
    output_path: Path,
    site_name: str,
    display_address: str,
    timezone: ZoneInfo,
    days: list[date],
) -> None:
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), PAPER)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((36, 36, WIDTH - 36, HEIGHT - 36), radius=20, outline="#b9ad95", width=3)
    _paste_portrait(canvas, card.portrait_path)
    draw = ImageDraw.Draw(canvas)

    x = 850
    draw.text((x, 92), "BACKYARD FIELD NOTES", font=_font(28, bold=True), fill=ACCENT)
    draw.text((x, 150), card.common_name, font=_font(66, bold=True), fill=INK)
    draw.text((x, 238), card.scientific_name, font=_font(33, italic=True), fill=MUTED)

    draw.line((x, 300, 1800, 300), fill="#c6baa2", width=2)
    draw.text((x, 322), "IDENTIFICATION CUES", font=_font(27, bold=True), fill=ACCENT)
    cues = [line.strip(" -•\t") for line in card.cues.splitlines() if line.strip()]
    if not cues:
        cues = ["Field identification cues unavailable; check a local field guide."]
    y = 366
    for cue in cues[:3]:
        draw.ellipse((x, y + 11, x + 12, y + 23), fill=ACCENT)
        y = _draw_wrapped(draw, cue, (x + 28, y), _font(27), 880, line_height=36, max_lines=2) + 10

    draw.line((x, 625, 1800, 625), fill="#c6baa2", width=2)
    draw.text((x, 648), "14-DAY ACTIVITY", font=_font(27, bold=True), fill=ACCENT)
    start_x = x + 6
    dot_y = 704
    spacing = 63
    max_count = max(card.daily_counts.values(), default=0)
    for index, day in enumerate(days):
        count = card.daily_counts.get(day, 0)
        cx = start_x + index * spacing
        radius = 15 if count else 10
        fill = ACCENT if count else "#d2c8b5"
        draw.ellipse((cx, dot_y, cx + radius * 2, dot_y + radius * 2), fill=fill)
        label = day.strftime("%d")
        draw.text((cx - 1, dot_y + 38), label, font=_font(17), fill=MUTED)
        if count and max_count > 1:
            draw.text((cx - 3, dot_y - 27), str(count), font=_font(16, bold=True), fill=INK)

    last_heard = card.last_heard.astimezone(timezone)
    draw.text((x, 780), "LAST HEARD", font=_font(23, bold=True), fill=MUTED)
    draw.text(
        (x, 817),
        last_heard.strftime("%a, %b %-d · %-I:%M %p"),
        font=_font(34, bold=True),
        fill=INK,
    )
    draw.text((x + 570, 780), "QUALIFYING CALLS", font=_font(23, bold=True), fill=MUTED)
    draw.text((x + 570, 817), str(card.calls), font=_font(38, bold=True), fill=INK)

    draw.line((x, 900, 1800, 900), fill="#c6baa2", width=2)
    draw.text((x, 924), site_name, font=_font(22, bold=True), fill=MUTED)
    draw.text((x, 956), display_address, font=_font(27), fill=INK)
    _save_image(canvas, output_path)


def render_quiet_card(
    scene_path: Path,
    output_path: Path,
    site_name: str,
    display_address: str,
) -> None:
    canvas = Image.new("RGB", (WIDTH, HEIGHT), PAPER)
    with Image.open(scene_path) as source:
        scene = ImageOps.fit(source.convert("RGB"), (WIDTH, 810), method=Image.Resampling.LANCZOS)
    canvas.paste(scene, (0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 810, WIDTH, HEIGHT), fill=PAPER)
    draw.text((76, 850), "A QUIET BACKYARD", font=_font(44, bold=True), fill=INK)
    draw.text((78, 918), "No qualifying bird detections in the past 14 days.", font=_font(29), fill=MUTED)
    draw.text((78, 986), f"{site_name}  ·  {display_address}", font=_font(24), fill=INK)
    _save_image(canvas, output_path)


def _save_image(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rgb = image.convert("RGB")
    temp = path.with_suffix(".tmp.png")
    rgb.save(temp, format="PNG", optimize=True)
    temp.replace(path)
