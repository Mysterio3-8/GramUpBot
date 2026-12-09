"""Генератор фирменных ассетов PR TRON без внешних сервисов.

Создаёт:
  assets/brand/logo.png       — аватар бота 512×512
  assets/brand/banner.png     — обложка 1280×480
  assets/brand/welcome.mp4    — анимация приветствия 1080×1080, 6 с
  assets/brand/welcome.gif    — короткая GIF-версия (3 с)

Запуск:  python tools/make_assets.py
"""
from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE = Path(__file__).resolve().parent.parent
OUT = BASE / "assets" / "brand"
OUT.mkdir(parents=True, exist_ok=True)

W = H = 1080
CYAN = (34, 211, 238)
VIOLET = (124, 58, 237)
NAVY = (7, 11, 24)
NAVY_2 = (11, 18, 38)
WHITE = (236, 245, 255)

FONT_BOLD = Path("C:/Windows/Fonts/segoeuib.ttf")
FONT_REG = Path("C:/Windows/Fonts/segoeui.ttf")


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold else FONT_REG
    if path.exists():
        return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size)


def radial_bg(size: int = W) -> Image.Image:
    """Тёмный радиальный градиент с холодным свечением в центре."""
    img = Image.new("RGB", (size, size), NAVY)
    px = img.load()
    cx = cy = size / 2
    maxd = math.hypot(cx, cy)
    for y in range(size):
        for x in range(size):
            d = math.hypot(x - cx, y - cy) / maxd
            t = max(0.0, 1.0 - d) ** 2
            r = int(NAVY[0] + (NAVY_2[0] - NAVY[0]) * t + 8 * t)
            g = int(NAVY[1] + (NAVY_2[1] - NAVY[1]) * t + 24 * t)
            b = int(NAVY[2] + (NAVY_2[2] - NAVY[2]) * t + 42 * t)
            px[x, y] = (min(r, 255), min(g, 255), min(b, 255))
    return img


def glow_arc(size: int, radius: int, width: int, start: float, end: float,
             color: tuple[int, int, int], alpha: int = 255) -> Image.Image:
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx = cy = size / 2
    box = (cx - radius, cy - radius, cx + radius, cy + radius)
    d.arc(box, start=start, end=end, fill=color + (alpha,), width=width)
    return layer


def paper_plane(size: int, scale: float = 1.0, color: tuple[int, int, int] = WHITE) -> Image.Image:
    """Знак: стилизованный бумажный самолётик внутри кольца."""
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx = cy = size / 2
    s = size * 0.28 * scale
    pts = [
        (cx - s * 1.05, cy + s * 0.55),
        (cx + s * 1.15, cy - s * 0.55),
        (cx + s * 0.12, cy + s * 0.68),
        (cx - s * 0.02, cy + s * 0.06),
    ]
    d.polygon(pts, fill=color + (255,))
    # внутренняя складка
    d.polygon(
        [(cx - s * 1.05, cy + s * 0.55), (cx - s * 0.02, cy + s * 0.06), (cx + s * 0.12, cy + s * 0.68)],
        fill=(150, 225, 255, 255),
    )
    return layer


def logo(size: int = 512) -> Image.Image:
    base = radial_bg(size).convert("RGBA")
    halo = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(halo)
    d.ellipse((size * 0.16, size * 0.16, size * 0.84, size * 0.84), fill=CYAN + (60,))
    halo = halo.filter(ImageFilter.GaussianBlur(size * 0.09))
    base = Image.alpha_composite(base, halo)

    ring = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ring = Image.alpha_composite(ring, glow_arc(size, int(size * 0.33), int(size * 0.022), 0, 140, VIOLET))
    ring = Image.alpha_composite(ring, glow_arc(size, int(size * 0.33), int(size * 0.022), 180, 320, CYAN))
    ring = Image.alpha_composite(ring, glow_arc(size, int(size * 0.39), max(1, int(size * 0.006)), 0, 360, CYAN, 70))
    base = Image.alpha_composite(base, ring.filter(ImageFilter.GaussianBlur(1)))

    shadow = paper_plane(size, 1.0, CYAN)
    base = Image.alpha_composite(base, shadow.filter(ImageFilter.GaussianBlur(size * 0.02)))

    plane = paper_plane(size, 1.0)
    base = Image.alpha_composite(base, plane)
    return base.convert("RGB")


def banner() -> Image.Image:
    width, height = 1280, 480
    img = Image.new("RGB", (width, height), NAVY)
    px = img.load()
    for y in range(height):
        for x in range(width):
            t = (x / width) * 0.6 + (1 - y / height) * 0.4
            px[x, y] = (
                int(NAVY[0] + (VIOLET[0] - NAVY[0]) * t * 0.35),
                int(NAVY[1] + (CYAN[1] - NAVY[1]) * t * 0.25),
                int(NAVY[2] + (CYAN[2] - NAVY[2]) * t * 0.35),
            )
    canvas = img.convert("RGBA")

    # кольца справа
    rings = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(rings)
    cx, cy = width * 0.86, height * 0.5
    for i, r in enumerate((120, 175, 235)):
        color = CYAN if i % 2 == 0 else VIOLET
        d.arc((cx - r, cy - r, cx + r, cy + r), 210, 330, fill=color + (220,), width=3)
    canvas = Image.alpha_composite(canvas, rings.filter(ImageFilter.GaussianBlur(0.6)))
    canvas.alpha_composite(paper_plane(height, 0.55).resize((height, height)), (int(cx - height / 2), 0))

    d = ImageDraw.Draw(canvas)
    d.text((80, 150), "PR TRON", font=font(96, True), fill=WHITE)
    d.text((86, 270), "Продвижение в Telegram без бюджета", font=font(34), fill=(160, 200, 235))
    d.text((86, 330), "Подписки · Просмотры · Реакции · Боты · Буст", font=font(26), fill=CYAN)
    return canvas.convert("RGB")


_BG_CACHE: dict[int, Image.Image] = {}


def bg_for(size: int) -> Image.Image:
    if size not in _BG_CACHE:
        _BG_CACHE[size] = radial_bg(size).convert("RGBA")
    return _BG_CACHE[size].copy()


def slide(text_main: str, text_sub: str, phase: float, size: int = W) -> Image.Image:
    base = bg_for(size)

    # пульсирующие кольца
    overlay = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    for i in range(3):
        r = int(size * (0.22 + 0.09 * i + 0.03 * math.sin(phase * 2 * math.pi + i)))
        alpha = int(140 - 35 * i)
        color = CYAN if i % 2 == 0 else VIOLET
        overlay = Image.alpha_composite(
            overlay, glow_arc(size, r, max(2, int(size * 0.004)), 0, 360, color, alpha)
        )
    overlay = overlay.filter(ImageFilter.GaussianBlur(4))
    base = Image.alpha_composite(base, overlay)

    # вращающаяся дуга
    angle = phase * 360
    arc = glow_arc(size, int(size * 0.33), int(size * 0.012), angle, angle + 120, CYAN, 230)
    arc = Image.alpha_composite(arc, glow_arc(size, int(size * 0.33), int(size * 0.012), angle + 180, angle + 300, VIOLET, 230))
    base = Image.alpha_composite(base, arc.filter(ImageFilter.GaussianBlur(2)))

    plane = paper_plane(size, 0.85)
    base = Image.alpha_composite(base, plane.filter(ImageFilter.GaussianBlur(size * 0.015)))
    base = Image.alpha_composite(base, plane)

    d = ImageDraw.Draw(base)
    f_big = font(78, True)
    f_mid = font(40, True)
    f_sub = font(30)

    # подложка под текст, чтобы кольца не мешали читаемости
    band = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bd = ImageDraw.Draw(band)
    bd.rectangle((0, int(size * 0.68), size, size), fill=(7, 11, 24, 200))
    band = band.filter(ImageFilter.GaussianBlur(40))
    base = Image.alpha_composite(base, band)
    d = ImageDraw.Draw(base)

    def center(text: str, y: int, f, fill) -> None:
        w = d.textlength(text, font=f)
        d.text(((size - w) / 2, y), text, font=f, fill=fill)

    center("PR TRON", int(size * 0.715), f_big, WHITE)
    center(text_main, int(size * 0.795), f_mid, CYAN)
    center(text_sub, int(size * 0.862), f_sub, (170, 205, 235))
    return base.convert("RGB")


def make_welcome_video() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="PRTRON_"))
    slides = [
        ("Реклама без бюджета", "Зарабатывайте TRON, выполняя простые задания"),
        ("Подписки · Просмотры", "Реакции · Боты · Буст"),
        ("Вкладывайте TRON", "в продвижение своих каналов и групп"),
    ]
    fps = 25
    per_slide = 2.0
    total = int(len(slides) * per_slide * fps)
    idx = 0
    for s_i, (main, sub) in enumerate(slides):
        for frame in range(int(per_slide * fps)):
            phase = frame / (per_slide * fps)
            img = slide(main, sub, phase)
            img.save(tmp / f"f{idx:04d}.png")
            idx += 1

    out = OUT / "welcome.mp4"
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-framerate", str(fps), "-i", str(tmp / "f%04d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-crf", "20", "-movflags", "+faststart", str(out),
    ]
    subprocess.run(cmd, check=True)

    # короткая gif
    gif = OUT / "welcome.gif"
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error", "-i", str(out),
            "-vf", "fps=15,scale=480:-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse",
            str(gif),
        ],
        check=True,
    )
    shutil.rmtree(tmp, ignore_errors=True)
    return out


if __name__ == "__main__":
    logo(512).save(OUT / "logo.png")
    banner().save(OUT / "banner.png")
    video = make_welcome_video()
    print("Готово:", OUT / "logo.png", OUT / "banner.png", video, OUT / "welcome.gif", sep="\n")
