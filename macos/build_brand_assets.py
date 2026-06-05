#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont


ROOT = Path(__file__).resolve().parent
ASSET_DIR = ROOT / "generated_assets"
ICONSET_DIR = ASSET_DIR / "mist.iconset"
BACKGROUND_PATH = ASSET_DIR / "dmg_background.png"


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Helvetica.ttc",
        "/System/Library/Fonts/SFNS.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def _draw_icon(size: int) -> Image.Image:
    image = Image.new("RGBA", (size, size), (6, 11, 20, 255))
    draw = ImageDraw.Draw(image)

    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.rounded_rectangle(
        [size * 0.1, size * 0.12, size * 0.9, size * 0.92],
        radius=size * 0.24,
        fill=(0, 0, 0, 120),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(4, size // 18)))
    image.alpha_composite(shadow)

    outer_box = [size * 0.08, size * 0.08, size * 0.92, size * 0.92]
    for inset, alpha in ((0, 255), (size * 0.022, 210), (size * 0.05, 140)):
        draw.rounded_rectangle(
            [outer_box[0] + inset, outer_box[1] + inset, outer_box[2] - inset, outer_box[3] - inset],
            radius=max(6, int(size * 0.22)),
            fill=(12, 24 + int(inset), 44 + int(inset * 1.5), alpha),
        )

    draw.rounded_rectangle(
        [size * 0.12, size * 0.12, size * 0.88, size * 0.88],
        radius=max(8, int(size * 0.2)),
        fill=(15, 53, 102, 255),
        outline=(147, 233, 255, 220),
        width=max(2, size // 48),
    )

    panel = [size * 0.2, size * 0.23, size * 0.8, size * 0.78]
    draw.rounded_rectangle(panel, radius=max(6, int(size * 0.12)), fill=(8, 23, 47, 214))

    tile_size = size * 0.12
    tile_gap = size * 0.035
    tile_start_x = size * 0.33
    tile_start_y = size * 0.34
    tile_colors = [
        (255, 191, 71, 255),
        (103, 224, 255, 255),
        (104, 242, 176, 255),
        (245, 250, 255, 245),
    ]
    for row in range(2):
        for col in range(2):
            idx = row * 2 + col
            x = tile_start_x + col * (tile_size + tile_gap)
            y = tile_start_y + row * (tile_size + tile_gap)
            draw.rounded_rectangle(
                [x, y, x + tile_size, y + tile_size],
                radius=max(3, int(tile_size * 0.28)),
                fill=tile_colors[idx],
            )

    draw.line((size * 0.3, size * 0.67, size * 0.7, size * 0.67), fill=(130, 226, 255, 100), width=max(2, size // 80))
    for arc_radius, alpha in ((0.16, 255), (0.26, 175), (0.36, 95)):
        draw.arc(
            [size * 0.5 - size * arc_radius, size * 0.28 - size * arc_radius * 0.45, size * 0.5 + size * arc_radius, size * 0.28 + size * arc_radius],
            start=212,
            end=328,
            fill=(255, 255, 255, alpha),
            width=max(2, size // 56),
        )

    chip_box = [size * 0.23, size * 0.7, size * 0.77, size * 0.82]
    draw.rounded_rectangle(chip_box, radius=max(4, int(size * 0.05)), fill=(8, 18, 36, 220), outline=(120, 227, 255, 120), width=max(1, size // 96))
    title_font = _font(max(8, size // 10))
    draw.text((size * 0.5, size * 0.755), "MIST AP", anchor="mm", font=title_font, fill=(240, 250, 255, 240))
    return image


def _draw_background() -> Image.Image:
    width, height = 960, 600
    background = Image.new("RGBA", (width, height), (7, 11, 18, 255))
    draw = ImageDraw.Draw(background)

    for y in range(height):
        ratio = y / height
        color = (
            int(7 + 18 * ratio),
            int(11 + 26 * ratio),
            int(18 + 58 * ratio),
            255,
        )
        draw.line((0, y, width, y), fill=color)

    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    glow_draw.ellipse((20, 40, 460, 500), fill=(44, 151, 255, 92))
    glow_draw.ellipse((480, 0, 1040, 520), fill=(68, 255, 212, 38))
    glow_draw.rounded_rectangle((76, 72, 472, 488), radius=56, fill=(7, 22, 45, 150))
    glow = glow.filter(ImageFilter.GaussianBlur(40))
    background.alpha_composite(glow)

    card = (54, 54, width - 54, height - 54)
    draw.rounded_rectangle(card, radius=34, outline=(150, 228, 255, 88), width=2, fill=(7, 15, 30, 80))

    hero = Image.new("RGBA", (340, 340), (0, 0, 0, 0))
    hero_draw = ImageDraw.Draw(hero)
    hero_draw.rounded_rectangle((24, 22, 316, 318), radius=68, fill=(11, 38, 76, 245), outline=(130, 226, 255, 210), width=4)
    hero_draw.rounded_rectangle((52, 58, 288, 278), radius=42, fill=(8, 24, 47, 235))
    tile_origin_x = 98
    tile_origin_y = 98
    tile_size = 56
    tile_gap = 16
    tile_colors = [(255, 191, 71, 255), (103, 224, 255, 255), (104, 242, 176, 255), (245, 250, 255, 245)]
    for row in range(2):
        for col in range(2):
            idx = row * 2 + col
            x = tile_origin_x + col * (tile_size + tile_gap)
            y = tile_origin_y + row * (tile_size + tile_gap)
            hero_draw.rounded_rectangle((x, y, x + tile_size, y + tile_size), radius=16, fill=tile_colors[idx])
    hero_draw.line((112, 258, 228, 258), fill=(130, 226, 255, 100), width=4)
    for radius, alpha in ((54, 255), (82, 170), (110, 92)):
        hero_draw.arc((170 - radius, 118 - radius * 0.58, 170 + radius, 118 + radius), start=212, end=328, fill=(255, 255, 255, alpha), width=5)
    background.alpha_composite(hero, (92, 126))

    title_font = _font(56)
    subtitle_font = _font(24)
    body_font = _font(18)
    draw.text((486, 116), "Mist AP Replicator", font=title_font, fill=(255, 255, 255, 245))
    draw.text((488, 188), "Mist-inspired AP WLAN replication, now packaged for macOS.", font=subtitle_font, fill=(178, 234, 255, 234))
    draw.text((488, 246), "Drop your app into Applications to install.", font=body_font, fill=(229, 240, 248, 218))
    draw.text((488, 278), "Launch it as a desktop app and manage Mist WLAN payloads locally.", font=body_font, fill=(229, 240, 248, 196))
    draw.text((488, 310), "Your embedded runtime and logs stay under your user Library.", font=body_font, fill=(229, 240, 248, 182))

    accent = (488, 350, 850, 426)
    draw.rounded_rectangle(accent, radius=24, fill=(9, 23, 46, 205), outline=(128, 226, 255, 96), width=2)
    draw.text((520, 374), "Native window", font=_font(26), fill=(255, 255, 255, 242))
    draw.text((520, 404), "Streamlit UI wrapped in a local WebKit desktop shell", font=_font(16), fill=(181, 232, 255, 220))
    return background


def main() -> None:
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    if ICONSET_DIR.exists():
        for child in ICONSET_DIR.iterdir():
            child.unlink()
    else:
        ICONSET_DIR.mkdir(parents=True)

    sizes = [16, 32, 64, 128, 256, 512]
    for size in sizes:
        image = _draw_icon(size)
        image.save(ICONSET_DIR / f"icon_{size}x{size}.png")
        image.resize((size * 2, size * 2), Image.LANCZOS).save(ICONSET_DIR / f"icon_{size}x{size}@2x.png")

    _draw_background().save(BACKGROUND_PATH)
    print(f"Generated iconset at {ICONSET_DIR}")
    print(f"Generated DMG background at {BACKGROUND_PATH}")


if __name__ == "__main__":
    main()