"""Generate a Config Wizard app icon (1024x1024 PNG) + .icns.

Produces:
  macos/assets/ConfigWizard.png   (1024x1024 master)
  macos/assets/ConfigWizard.icns  (multi-resolution macOS icon)

The design is a friendly robot head on a rounded-square gradient tile,
matching the indigo/violet gradient used in the Config Wizard UI hero.
"""
from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SIZE = 1024
HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)

PNG_PATH = ASSETS / "ConfigWizard.png"
ICNS_PATH = ASSETS / "ConfigWizard.icns"


def _gradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    """Diagonal gradient from top-left to bottom-right, exact `size` x `size`."""
    img = Image.new("RGB", (size, size), top)
    px = img.load()
    denom = (size - 1) * 2.0
    for y in range(size):
        for x in range(size):
            t = (x + y) / denom
            r = int(top[0] + (bottom[0] - top[0]) * t)
            g = int(top[1] + (bottom[1] - top[1]) * t)
            b = int(top[2] + (bottom[2] - top[2]) * t)
            px[x, y] = (r, g, b)
    return img


def _rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return mask


def make_icon() -> Image.Image:
    grad = _gradient(SIZE, (31, 111, 235), (111, 66, 193))  # #1f6feb -> #6f42c1

    # Rounded-square tile (macOS Big Sur-ish corner radius ~ 22.5% of side).
    tile = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    tile.paste(grad, (0, 0), _rounded_mask(SIZE, int(SIZE * 0.225)))

    # Subtle inner highlight (top-left glow).
    glow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-SIZE * 0.25, -SIZE * 0.45, SIZE * 0.95, SIZE * 0.45),
               fill=(255, 255, 255, 55))
    glow = glow.filter(ImageFilter.GaussianBlur(SIZE * 0.06))
    tile = Image.alpha_composite(tile, glow)

    d = ImageDraw.Draw(tile)

    # Robot proportions
    cx, cy = SIZE // 2, int(SIZE * 0.56)
    head_w = int(SIZE * 0.58)
    head_h = int(SIZE * 0.46)
    head_r = int(SIZE * 0.10)

    # Antenna
    ant_top = (cx, int(SIZE * 0.16))
    ant_base = (cx, cy - head_h // 2)
    d.line([ant_base, ant_top], fill=(255, 255, 255, 230), width=int(SIZE * 0.018))
    d.ellipse(
        (ant_top[0] - SIZE * 0.045, ant_top[1] - SIZE * 0.045,
         ant_top[0] + SIZE * 0.045, ant_top[1] + SIZE * 0.045),
        fill=(255, 215, 0, 255),
        outline=(255, 255, 255, 230), width=int(SIZE * 0.008),
    )

    # Head body (rounded rect, soft white)
    head_box = (cx - head_w // 2, cy - head_h // 2, cx + head_w // 2, cy + head_h // 2)
    # drop shadow
    sh = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.rounded_rectangle(
        (head_box[0], head_box[1] + int(SIZE * 0.02),
         head_box[2], head_box[3] + int(SIZE * 0.02)),
        radius=head_r, fill=(0, 0, 0, 90),
    )
    sh = sh.filter(ImageFilter.GaussianBlur(SIZE * 0.018))
    tile = Image.alpha_composite(tile, sh)
    d = ImageDraw.Draw(tile)

    d.rounded_rectangle(head_box, radius=head_r,
                        fill=(248, 250, 252, 255),
                        outline=(255, 255, 255, 255),
                        width=int(SIZE * 0.006))

    # Inner face panel (slightly darker)
    pad = int(SIZE * 0.045)
    panel = (head_box[0] + pad, head_box[1] + pad,
             head_box[2] - pad, head_box[3] - pad)
    d.rounded_rectangle(panel, radius=int(head_r * 0.7),
                        fill=(232, 238, 248, 255))

    # Eyes
    eye_y = int(cy - head_h * 0.05)
    eye_r = int(SIZE * 0.055)
    eye_dx = int(head_w * 0.22)
    for ex in (cx - eye_dx, cx + eye_dx):
        d.ellipse((ex - eye_r, eye_y - eye_r, ex + eye_r, eye_y + eye_r),
                  fill=(31, 111, 235, 255))
        # highlight
        hr = int(eye_r * 0.35)
        d.ellipse((ex - eye_r * 0.35 - hr, eye_y - eye_r * 0.5 - hr,
                   ex - eye_r * 0.35 + hr, eye_y - eye_r * 0.5 + hr),
                  fill=(255, 255, 255, 230))

    # Smile (arc)
    mouth_box = (cx - int(head_w * 0.20), int(cy + head_h * 0.08),
                 cx + int(head_w * 0.20), int(cy + head_h * 0.28))
    d.arc(mouth_box, start=15, end=165,
          fill=(111, 66, 193, 255), width=int(SIZE * 0.022))

    # Side "ears"
    ear_w = int(SIZE * 0.035)
    ear_h = int(head_h * 0.30)
    for ex in (head_box[0] - ear_w, head_box[2]):
        d.rounded_rectangle(
            (ex, cy - ear_h // 2, ex + ear_w, cy + ear_h // 2),
            radius=int(ear_w * 0.4),
            fill=(255, 255, 255, 220),
        )

    # "CW" badge in the lower corner
    badge_r = int(SIZE * 0.12)
    bx, by = int(SIZE * 0.78), int(SIZE * 0.86)
    d.ellipse((bx - badge_r, by - badge_r, bx + badge_r, by + badge_r),
              fill=(255, 215, 0, 255),
              outline=(255, 255, 255, 230), width=int(SIZE * 0.010))
    try:
        from PIL import ImageFont
        font = None
        for cand in (
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/SFNS.ttf",
            "/Library/Fonts/Arial Bold.ttf",
        ):
            if Path(cand).exists():
                font = ImageFont.truetype(cand, int(badge_r * 1.05))
                break
        if font is not None:
            text = "CW"
            tb = d.textbbox((0, 0), text, font=font)
            tw = tb[2] - tb[0]
            th = tb[3] - tb[1]
            d.text((bx - tw / 2 - tb[0], by - th / 2 - tb[1]),
                   text, font=font, fill=(31, 111, 235, 255))
    except Exception:
        pass

    return tile


def build_icns(png_path: Path, icns_path: Path) -> None:
    if not shutil.which("iconutil") or not shutil.which("sips"):
        return
    with tempfile.TemporaryDirectory() as td:
        iconset = Path(td) / "ConfigWizard.iconset"
        iconset.mkdir()
        # macOS expects these sizes (1x and 2x).
        sizes = [
            (16, "icon_16x16.png"),
            (32, "icon_16x16@2x.png"),
            (32, "icon_32x32.png"),
            (64, "icon_32x32@2x.png"),
            (128, "icon_128x128.png"),
            (256, "icon_128x128@2x.png"),
            (256, "icon_256x256.png"),
            (512, "icon_256x256@2x.png"),
            (512, "icon_512x512.png"),
            (1024, "icon_512x512@2x.png"),
        ]
        for size, name in sizes:
            subprocess.run(
                ["sips", "-z", str(size), str(size), str(png_path),
                 "--out", str(iconset / name)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        subprocess.run(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)],
            check=True,
        )


def main() -> None:
    icon = make_icon()
    icon.save(PNG_PATH, "PNG")
    print(f"Wrote {PNG_PATH}")
    build_icns(PNG_PATH, ICNS_PATH)
    if ICNS_PATH.exists():
        print(f"Wrote {ICNS_PATH}")


if __name__ == "__main__":
    main()
