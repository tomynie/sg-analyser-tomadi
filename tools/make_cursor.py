"""Builds arrow.cur, the general mouse pointer of the app (V10), in the style of navigate/add/remove.cur:
cyan (82, 222, 216) with a black outline, 32x32, 32-bit Windows cursor, hotspot at the arrow tip.

    .venv\\Scripts\\python.exe tools\\make_cursor.py
"""
from pathlib import Path
import struct

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
CYAN, DARK = (82, 222, 216, 255), (0, 0, 0, 255)
S = 8                                   # drawn 8x larger, then reduced: smooth edges
ARROW = [(1, 1), (1, 21), (6, 16.5), (9.5, 24), (13, 22.5), (9.6, 15.2), (16, 15.2)]


def draw():
    big = Image.new('RGBA', (32 * S, 32 * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    pts = [(x * S, y * S) for x, y in ARROW]
    d.polygon(pts, fill=DARK)
    shrink = Image.new('L', big.size, 0)
    ImageDraw.Draw(shrink).polygon(pts, fill=255)
    inner = shrink.filter(ImageFilter.MinFilter(2 * S - 1))           # 1 px black outline after reduction
    big.paste(Image.new('RGBA', big.size, CYAN), (0, 0), inner)
    d.line([(4 * S, 6 * S), (4 * S, 15 * S)], fill=(210, 255, 252, 255), width=S)   # highlight stripe
    return big.resize((32, 32), Image.Resampling.LANCZOS)


def write_cur(img, path, hotspot=(1, 1)):
    w, h = img.size
    rows = [img.crop((0, y, w, y + 1)).tobytes('raw', 'BGRA') for y in range(h)]
    xor = b''.join(reversed(rows))                                       # bottom-up
    mask = b'\x00' * (4 * h)                                             # alpha channel is used
    bmp = struct.pack('<IiiHHIIiiII', 40, w, 2 * h, 1, 32, 0, len(xor) + len(mask), 0, 0, 0, 0) + xor + mask
    head = struct.pack('<HHH', 0, 2, 1) + struct.pack('<BBBBHHII', w, h, 0, 0, hotspot[0], hotspot[1], len(bmp), 22)
    path.write_bytes(head + bmp)


if __name__ == '__main__':
    write_cur(draw(), ROOT / 'arrow.cur')
    print('arrow.cur written')
