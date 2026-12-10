"""Генератор resources/icon.ico (Pillow).

Запуск:  .venv/bin/python scripts/make_icon.py
Рисует тёмный скруглённый квадрат с акцентной молнией («производительность»)
и подписью SAMP; сохраняет ICO с набором размеров для окна/области задач.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "resources" / "icon.ico"

SIZES = (16, 24, 32, 48, 64, 128, 256)
SS = 4  # суперсэмплинг для гладких краёв

BG = (23, 26, 33, 255)        # #171a21
BORDER = (79, 140, 255, 255)  # #4f8cff
BOLT = (107, 161, 255, 255)   # #6ba1ff
TEXT = (154, 160, 180, 255)   # #9aa0b4


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_master(size: int = 1024) -> Image.Image:
    """Один крупный кадр (RGBA), из него пишутся все размеры."""
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    radius = s // 5
    margin = s // 24
    border = max(2, s // 42)

    # Подложка + акцентная рамка.
    draw.rounded_rectangle(
        (margin, margin, s - margin, s - margin),
        radius=radius, fill=BG,
    )
    draw.rounded_rectangle(
        (margin, margin, s - margin, s - margin),
        radius=radius, outline=BORDER, width=border,
    )

    # Молния (классический zigzag, по долям холста).
    pts = [
        (0.545, 0.115), (0.290, 0.520), (0.450, 0.520),
        (0.400, 0.825), (0.710, 0.420), (0.545, 0.420),
        (0.670, 0.115),
    ]
    draw.polygon([(x * s, y * s) for x, y in pts], fill=BOLT)

    # Подпись.
    label = "SAMP"
    font = _font(int(s * 0.115))
    bbox = draw.textbbox((0, 0), label, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    # Слегка приглушённая подпись под молнией.
    y = int(s * 0.905) - th
    draw.text(((s - tw) / 2 - bbox[0], y), label, font=font, fill=TEXT)

    return img


def main() -> None:
    master = render_master(1024)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    frames = [master.resize((n, n), Image.LANCZOS) for n in SIZES]
    frames[-1].save(
        OUT, format="ICO",
        sizes=[(n, n) for n in SIZES],
        append_images=frames[:-1],
    )
    print(f"written: {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
