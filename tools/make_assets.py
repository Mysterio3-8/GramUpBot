"""Render PR TRON assets from the user-approved emerald coin (Pillow + ffmpeg)."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "assets" / "brand"
DARK = (3, 10, 9)
WHITE = "#F2FFF9"
MINT = "#5AFFC4"
MUTED = "#B8D3C9"
LANCZOS = Image.Resampling.LANCZOS

CARDS = (
    ("01_welcome", "PR TRON", "Выполняй задания. Продвигай свой канал."),
    ("02_earn", "Заработать", "Выполняй задания и получай баллы"),
    ("03_promote", "Продвижение", "Создай задание для своего канала"),
    ("04_account", "Мой кабинет", "Баланс, уровень и настройки"),
    ("05_checks", "Чеки PR TRON", "Поделись баллами"),
    ("06_referral", "Пригласи друга", "Поделись своей ссылкой"),
    ("07_levels", "Уровни", "Твой прогресс в PR TRON"),
    ("08_rules", "Правила PR TRON", ""),
    ("09_subscription", "Проверка подписки", "Подпишись, чтобы получить доступ"),
    ("10_statistics", "Статистика PR TRON", ""),
    ("11_support", "Поддержка", "Есть вопрос? Напиши нам"),
    ("12_empty", "Пока здесь пусто", ""),
)


@lru_cache(maxsize=64)
def font(size: int, bold: bool) -> ImageFont.FreeTypeFont:
    env = os.getenv("PRTRON_FONT_BOLD" if bold else "PRTRON_FONT_REGULAR")
    name = "NotoSans-Bold.ttf" if bold else "NotoSans-Regular.ttf"
    return ImageFont.truetype(env or name, size)


def label(im, content, x, y, size, *, bold=False, fill=WHITE, max_width=None, left=False):
    if not content:
        return
    while max_width and font(size, bold).getlength(content) > max_width:
        size -= 1
    ImageDraw.Draw(im).text(
        (x, y), content, font=font(size, bold), fill=fill, anchor="lm" if left else "mm"
    )


@lru_cache(maxsize=48)
def feather(size):
    # Blend the edges of the original black backdrop, not the coin or its mark.
    ramp = [
        max(0, min(255, round(255 * min(i, size - 1 - i) / (size * .105))))
        for i in range(size)
    ]
    first = Image.new("L", (size, 1))
    first.putdata(ramp)
    horizontal = first.resize((size, size))
    return ImageChops.multiply(horizontal, horizontal.transpose(Image.Transpose.TRANSPOSE))


def panel(coin, width, height, size, x, y):
    im = Image.new("RGB", (width, height), DARK)
    im.paste(coin.resize((size, size), LANCZOS),
             (round(x - size / 2), round(y - size / 2)), feather(size))
    return im


def square(coin, title, sub, *, size=1080, header="PR TRON", coin_size=550):
    im = panel(coin, size, size, round(size * coin_size / 1080), size / 2, size * .447)
    label(im, header, size / 2, size * .128, round(size * .034), bold=True, fill=MINT)
    label(im, title, size / 2, size * .756, round(size * .075), bold=True, max_width=size * .87)
    label(im, sub, size / 2, size * .848, round(size * .037), fill=MUTED, max_width=size * .85)
    return im


def save(im, relative):
    file = OUT / relative
    file.parent.mkdir(parents=True, exist_ok=True)
    im.save(file, optimize=True)


def sticker(coin, variant):
    size = 512
    art = coin.resize((size, size), LANCZOS).convert("RGBA")
    # Keep a softly feathered round background for Telegram stickers.
    mask = Image.new("L", art.size)
    draw = ImageDraw.Draw(mask)
    for offset in range(34):
        box = (13 + offset, 13 + offset, 498 - offset, 498 - offset)
        draw.ellipse(box, fill=round(255 * (offset + 1) / 34))
    art.putalpha(mask)
    draw = ImageDraw.Draw(art)
    if variant == "ray":
        draw.polygon([(418, 36), (389, 84), (409, 83), (397, 116),
                      (441, 63), (420, 64)], fill=MINT)
    if variant == "sparkle":
        for x, y, r in [(418, 83, 32), (75, 377, 19)]:
            k = r // 5
            draw.polygon([(x, y-r), (x+k, y-k), (x+r, y), (x+k, y+k),
                          (x, y+r), (x-k, y+k), (x-r, y), (x-k, y-k)], fill=MINT)
    return art


def animation(still, output, duration, temp):
    source = temp / (output.stem + ".png")
    still.save(source)
    # A gentle pulse in the midtones; no hard crop boundaries or moving captions.
    vf = "eq=gamma='1+0.07*(1-cos(2*PI*t/3))':eval=frame,format=yuv420p"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-filter_complex_threads", "1",
         "-loop", "1", "-framerate", "24", "-i", str(source), "-t", str(duration),
         "-vf", vf, "-an", "-c:v", "libx264", "-threads", "2",
         "-crf", "21", "-movflags", "+faststart", str(output)],
        check=True,
    )


def main():
    if not shutil.which("ffmpeg"):
        raise SystemExit("Install ffmpeg before building the brand assets.")
    coin = Image.open(OUT / "coin_master.webp").convert("RGB")
    if coin.width != coin.height:
        raise ValueError("The approved logo source must be square.")

    for key, title, sub in CARDS:
        save(square(coin, title, sub, header="" if key == "01_welcome" else "PR TRON"),
             f"cards/{key}.png")

    logo = coin.resize((1024, 1024), LANCZOS)
    save(logo, "logo.png")
    save(logo, "cards/16_avatar.png")

    banner = panel(coin, 1280, 640, 628, 955, 315)
    label(banner, "PR TRON", 88, 247, 110, bold=True, left=True, max_width=595)
    label(banner, "Продвижение в Telegram", 91, 350, 47, bold=True, left=True, max_width=570)
    label(banner, "без бюджета", 91, 412, 47, bold=True, fill=MINT, left=True)
    save(banner, "banner.png")
    save(banner, "cards/13_banner.png")

    promo = square(coin, "Продвижение без бюджета", "Подписки · Просмотры · Реакции")
    save(promo, "promo_post.png")
    save(promo, "cards/14_promo_post.png")

    story = panel(coin, 1080, 1920, 1000, 540, 832)
    label(story, "PR TRON", 540, 350, 50, bold=True, fill=MINT)
    label(story, "Продвижение в Telegram", 540, 1330, 76, bold=True, max_width=940)
    label(story, "без бюджета", 540, 1438, 76, bold=True)
    save(story, "story.png")
    save(story, "cards/15_story.png")

    for variant in ("default", "ray", "sparkle"):
        save(sticker(coin, variant), f"stickers/sticker_{variant}.png")

    welcome = square(coin, "PR TRON", "Продвижение в Telegram без бюджета", header="")
    level = square(coin, "Новый уровень!", "Новые возможности в PR TRON")
    save(level, "levelup_card.png")
    with tempfile.TemporaryDirectory(prefix="pr-tron-") as dst:
        animation(welcome, OUT / "welcome.mp4", 6, Path(dst))
        animation(level, OUT / "levelup.mp4", 3, Path(dst))
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-filter_complex_threads", "1",
             "-i", str(OUT / "welcome.mp4"),
             "-filter_complex",
             "fps=10,scale=540:540:flags=lanczos,split[a][b];"
             "[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer:bayer_scale=4",
             "-loop", "0", str(OUT / "welcome.gif")],
            check=True,
        )


if __name__ == "__main__":
    main()
