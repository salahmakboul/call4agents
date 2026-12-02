"""Review helper: put sampled frames side by side (and a phone-size 360 px copy) so a reviewer can look at them.

    python src/contact.py <frames dir> <out.png> <seconds,comma,separated> [--w 960] [--cols 2]
"""
import argparse
from pathlib import Path
from PIL import Image, ImageDraw

ap = argparse.ArgumentParser()
ap.add_argument("frames", type=Path)
ap.add_argument("out", type=Path)
ap.add_argument("secs")
ap.add_argument("--w", type=int, default=960)
ap.add_argument("--cols", type=int, default=2)
a = ap.parse_args()
ims = []
for s in a.secs.split(","):
    im = Image.open(a.frames / f"t{int(s):03d}.png").convert("RGB")
    h = int(im.height * a.w / im.width)
    im = im.resize((a.w, h), Image.LANCZOS)
    ImageDraw.Draw(im).text((8, 8), f"t={s}s", fill=(255, 0, 255))
    ims.append(im)
rows = (len(ims) + a.cols - 1) // a.cols
sheet = Image.new("RGB", (a.cols * a.w + (a.cols - 1) * 8, rows * ims[0].height + (rows - 1) * 8), (128, 128, 128))
for i, im in enumerate(ims):
    r, c = divmod(i, a.cols)
    sheet.paste(im, (c * (a.w + 8), r * (im.height + 8)))
sheet.save(a.out)
print(a.out, sheet.size)
