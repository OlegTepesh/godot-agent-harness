#!/usr/bin/env python3
"""Make a labelled contact sheet from PNGs in a folder (for gate reviews)."""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw

BG = (52, 56, 72)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder")
    p.add_argument("--out", required=True)
    p.add_argument("--columns", type=int, default=8)
    p.add_argument("--thumb", type=int, default=160, help="cell size in px (use game scale to judge readability)")
    p.add_argument("--cell-h", type=int, default=0, help="cell height in px (default: --thumb, square cells)")
    args = p.parse_args()
    cell_h = args.cell_h or args.thumb

    files = sorted(Path(args.folder).rglob("*.png"))
    if not files:
        raise SystemExit(f"no PNG files in {args.folder}")
    label_h = 18
    rows = (len(files) + args.columns - 1) // args.columns
    sheet = Image.new("RGB", (args.columns * args.thumb, rows * (cell_h + label_h)), BG)
    draw = ImageDraw.Draw(sheet)
    for i, f in enumerate(files):
        img = Image.open(f).convert("RGBA")
        img.thumbnail((args.thumb, cell_h), Image.LANCZOS)
        x, y = (i % args.columns) * args.thumb, (i // args.columns) * (cell_h + label_h)
        cell = Image.new("RGBA", (args.thumb, cell_h), BG + (255,))
        cell.alpha_composite(img, ((args.thumb - img.width) // 2, (cell_h - img.height) // 2))
        sheet.paste(cell.convert("RGB"), (x, y))
        draw.text((x + 4, y + cell_h + 2), str(f.relative_to(args.folder))[:28], fill=(230, 230, 230))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(args.out)
    print(f"{args.out}: {len(files)} images")


if __name__ == "__main__":
    main()
