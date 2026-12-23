#!/usr/bin/env python3
"""Render the local PassMuster end card and the 3:2 Blue Peter flag.

The end card is built locally on purpose: no generated typography in the
footage, and the same card can be reused by every job.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONT_BOLD = Path(r"C:\Windows\Fonts\arialbd.ttf")
FONT_REGULAR = Path(r"C:\Windows\Fonts\arial.ttf")

W, H = 720, 1280


def load_brand(brand_id: str) -> dict:
    path = ROOT / "brands" / brand_id / "brand.json"
    return json.loads(path.read_text(encoding="utf-8"))


def make_flag(brand: dict) -> Image.Image:
    """3:2 Blue Peter: blue field, white centre 1/3 of width and height."""
    flag = Image.new("RGB", (1080, 720), brand["colors"]["signal_blue"])
    draw = ImageDraw.Draw(flag)
    draw.rectangle([360, 240, 720, 480], fill=brand["colors"]["white"])
    return flag


def make_endcard(brand: dict, variant: str = "default") -> Image.Image:
    colors = brand["colors"]
    card = Image.new("RGB", (W, H), colors["dark"])
    draw = ImageDraw.Draw(card)

    flag = make_flag(brand).resize((216, 144), Image.Resampling.LANCZOS)
    card.paste(flag, ((W - 216) // 2, 250))

    title_font = ImageFont.truetype(str(FONT_BOLD), 100)
    sub_font = ImageFont.truetype(str(FONT_REGULAR), 33)
    cta_font = ImageFont.truetype(str(FONT_BOLD), 27 if variant == "b2b" else 31)
    url_font = ImageFont.truetype(str(FONT_BOLD), 44)

    endcard = brand.get("endcard_b2b" if variant == "b2b" else "endcard", brand["endcard"])
    draw.text((W / 2, 500), endcard["title"], font=title_font,
              fill=colors["white"], anchor="mm")
    draw.text((W / 2, 620), endcard["subtitle"], font=sub_font,
              fill=(214, 223, 242), anchor="mm")

    if endcard.get("label"):
        label_font = ImageFont.truetype(str(FONT_BOLD), 22)
        draw.text((W / 2, 688), endcard["label"], font=label_font,
                  fill=colors["yellow"], anchor="mm")

    pill_w, pill_h = (640 if variant == "b2b" else 548), 94
    pill_x, pill_y = (W - pill_w) // 2, 728
    draw.rounded_rectangle([pill_x, pill_y, pill_x + pill_w, pill_y + pill_h],
                           radius=47, fill=colors["yellow"])
    draw.text((W / 2, pill_y + pill_h / 2), endcard["cta"], font=cta_font,
              fill=colors["dark"], anchor="mm")

    draw.text((W / 2, 900), endcard["url"], font=url_font,
              fill=colors["white"], anchor="mm")

    return card


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--brand", default="passmuster")
    parser.add_argument("--variant", choices=("default", "b2b"), default="default")
    parser.add_argument("--out")
    args = parser.parse_args()

    brand = load_brand(args.brand)
    flag_path = ROOT / "brands" / args.brand / brand["assets"]["flag_3x2"]
    flag_path.parent.mkdir(parents=True, exist_ok=True)
    make_flag(brand).save(flag_path)
    print(f"flag  -> {flag_path}")

    if args.out:
        out = Path(args.out)
    elif args.variant == "b2b":
        out = ROOT / "jobs" / "g7-company-fleet" / "endcard.png"
    else:
        out = ROOT / "jobs" / "pilot-c-15s" / "endcard.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    make_endcard(brand, args.variant).save(out)
    print(f"card  -> {out} ({W}x{H}, {args.variant})")


if __name__ == "__main__":
    main()
