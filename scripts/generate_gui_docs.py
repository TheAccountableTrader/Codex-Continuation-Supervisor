from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

try:
    import pygetwindow as gw
    from PIL import Image, ImageDraw, ImageFont, ImageGrab
except Exception as exc:  # pragma: no cover - documentation helper
    print(f"IMPORT_ERROR: {exc}")
    sys.exit(1)


WINDOW_TITLE = "Codex Continuation Supervisor"
OUTPUT_DIR = Path("docs/images")
OVERVIEW_PATH = OUTPUT_DIR / "gui-overview.png"
HIGHLIGHTS_PATH = OUTPUT_DIR / "gui-highlights.png"
RIGHT_MARGIN = 470
BOTTOM_MARGIN = 250
BACKGROUND = "#f7f5f2"
ACCENT = "#ff6b3d"
TEXT = "#1f2328"
CALLOUT_FILL = "#fff7de"
LINE = "#3d4b5a"


@dataclass(frozen=True)
class Callout:
    number: int
    title: str
    body: str
    anchor: tuple[int, int]
    box: tuple[int, int, int, int]


CALLOUTS = [
    Callout(
        1,
        "Session settings",
        "Target window match, idle thresholds, poll interval, cooldown, and monitor ratio.",
        (365, 115),
        (0, 24, 0, 0),
    ),
    Callout(
        2,
        "Profiles and input capture",
        "Reusable presets plus the saved click point and inline 5-second capture countdown.",
        (500, 258),
        (0, 128, 0, 0),
    ),
    Callout(
        3,
        "Continuation prompt",
        "The exact instruction pasted into Codex when a nudge becomes eligible.",
        (442, 365),
        (0, 232, 0, 0),
    ),
    Callout(
        4,
        "Action buttons",
        "Start, stop, preview target, focus test, and one-shot send for validation.",
        (324, 505),
        (0, 336, 0, 0),
    ),
    Callout(
        5,
        "Live status",
        "Current state, gate reason, last action, recent error, and nudge counter.",
        (278, 623),
        (0, 440, 0, 0),
    ),
    Callout(
        6,
        "Countdown timers",
        "Session, Codex idle, user idle, and cooldown timing in one glance.",
        (794, 625),
        (0, 544, 0, 0),
    ),
    Callout(
        7,
        "Event log",
        "Scrolling activity history for polling, captures, sends, and failures.",
        (145, 723),
        (28, 0, 0, 0),
    ),
]


def get_font(size: int) -> ImageFont.ImageFont:
    for candidate in ("arial.ttf", "segoeui.ttf", "calibri.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:
            continue
    return ImageFont.load_default()


def find_window() -> object:
    windows = [w for w in gw.getAllWindows() if w.title == WINDOW_TITLE and w.width > 200 and w.height > 200]
    if not windows:
        raise RuntimeError(f"Window '{WINDOW_TITLE}' was not found.")
    return windows[0]


def capture_window() -> Image.Image:
    window = find_window()
    left = int(window.left)
    top = int(window.top)
    right = left + int(window.width)
    bottom = top + int(window.height)
    return ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)


def text_block(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = word if not current else f"{current} {word}"
        width = draw.textbbox((0, 0), trial, font=font)[2]
        if width <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def draw_marker(draw: ImageDraw.ImageDraw, x: int, y: int, number: int, font: ImageFont.ImageFont) -> None:
    radius = 18
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=ACCENT, outline="white", width=3)
    bbox = draw.textbbox((0, 0), str(number), font=font)
    tx = x - (bbox[2] - bbox[0]) / 2
    ty = y - (bbox[3] - bbox[1]) / 2 - 1
    draw.text((tx, ty), str(number), fill="white", font=font)


def draw_callout(
    draw: ImageDraw.ImageDraw,
    callout: Callout,
    image_width: int,
    image_height: int,
    title_font: ImageFont.ImageFont,
    body_font: ImageFont.ImageFont,
    marker_font: ImageFont.ImageFont,
) -> None:
    ax, ay = callout.anchor
    bx, by, _, _ = callout.box
    if by == 0:
        by = image_height + 26
        bx = 28
        max_width = image_width + RIGHT_MARGIN - 56
    else:
        bx = image_width + 22
        max_width = RIGHT_MARGIN - 44
    title = f"{callout.number}. {callout.title}"
    body_lines = text_block(draw, callout.body, body_font, max_width=max_width)
    title_box = draw.textbbox((0, 0), title, font=title_font)
    line_height = draw.textbbox((0, 0), "Ag", font=body_font)[3] + 4
    body_height = len(body_lines) * line_height
    box_width = max(
        title_box[2] - title_box[0],
        *(draw.textbbox((0, 0), line, font=body_font)[2] for line in body_lines),
    ) + 24
    box_height = (title_box[3] - title_box[1]) + body_height + 24
    x1, y1 = bx, by
    x2, y2 = x1 + box_width, y1 + box_height
    draw.rounded_rectangle((x1, y1, x2, y2), fill=CALLOUT_FILL, outline=ACCENT, width=3, radius=14)
    draw.text((x1 + 12, y1 + 10), title, fill=TEXT, font=title_font)
    cursor_y = y1 + 16 + (title_box[3] - title_box[1])
    for line in body_lines:
        draw.text((x1 + 12, cursor_y), line, fill=TEXT, font=body_font)
        cursor_y += line_height
    if by > image_height:
        target_x = x1 + min(box_width * 0.3, 120)
        target_y = y1
    else:
        target_x = x1
        target_y = y1 + min(box_height * 0.5, 70)
    draw.line((ax, ay, target_x, target_y), fill=LINE, width=3)
    draw_marker(draw, ax, ay, callout.number, marker_font)


def create_highlights(base: Image.Image) -> Image.Image:
    canvas = Image.new("RGB", (base.width + RIGHT_MARGIN, base.height + BOTTOM_MARGIN), BACKGROUND)
    canvas.paste(base, (0, 0))
    draw = ImageDraw.Draw(canvas)
    title_font = get_font(20)
    body_font = get_font(16)
    marker_font = get_font(18)

    for callout in CALLOUTS:
        draw_callout(draw, callout, base.width, base.height, title_font, body_font, marker_font)

    return canvas


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    base = capture_window()
    base.save(OVERVIEW_PATH)
    create_highlights(base).save(HIGHLIGHTS_PATH)
    print(OVERVIEW_PATH)
    print(HIGHLIGHTS_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
