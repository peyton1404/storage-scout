"""Makes the Storage Scout app icon from tools/logo_source.webp (the full logo with lettering).

The icon uses just the artwork (binoculars with folder lenses, the blue arc and the sparkle) on a
rounded black tile. The "STORAGE SCOUT" lettering is left out because it is unreadable at taskbar
size (16-32 px). Saves scout/assets/icon.ico plus PNGs for the window and the header.
Run after changing the source image:  python tools/make_icon.py   (needs: pip install pillow)
"""
import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "logo_source.webp")
OUT = os.path.join(HERE, "..", "scout", "assets")
S = 1024          # tile is built big, then shrunk, so small sizes stay smooth
MARGIN = 0.07     # space between the artwork and the tile edge


def artwork(src, binoculars_only=False):
    """Crop to the binoculars + arc + sparkle (everything above the lettering).
    binoculars_only: just the white binoculars, for tiny sizes where the arc would be a speck."""
    gray = src.convert("L")
    top_half = gray.crop((0, 0, src.width, int(src.height * 0.6)))   # lettering starts lower down
    if binoculars_only:   # white body only: the blue arc is darker in gray and drops out
        white = src.crop((0, 0, src.width, int(src.height * 0.6))).convert("HSV").getchannel("S")
        bright = top_half.point(lambda v: 255 if v > 170 else 0)
        low_sat = white.point(lambda v: 255 if v < 60 else 0)
        box = Image.composite(bright, Image.new("L", bright.size, 0), low_sat).getbbox()
    else:
        box = top_half.point(lambda v: 255 if v > 40 else 0).getbbox()
    pad = 14                                                          # keep the soft glow
    return src.crop((max(0, box[0] - pad), max(0, box[1] - pad),
                     min(src.width, box[2] + pad), min(src.height, box[3] + pad)))


def tile(art, margin=MARGIN):
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.22), fill=255)
    img.paste(Image.new("RGBA", (S, S), (0, 0, 0, 255)), (0, 0), mask)   # same black as the source
    room = int(S * (1 - 2 * margin))
    scale = min(room / art.width, room / art.height)
    a = art.convert("RGBA").resize((int(art.width * scale), int(art.height * scale)), Image.LANCZOS)
    img.paste(a, ((S - a.width) // 2, (S - a.height) // 2 + int(S * 0.02)))
    img.putalpha(mask)
    return img


def main():
    os.makedirs(OUT, exist_ok=True)
    src = Image.open(SOURCE).convert("RGB")
    big = tile(artwork(src))
    small = tile(artwork(src, binoculars_only=True), margin=0.05)   # used at 32 px and below
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    imgs = [(small if s <= 32 else big).resize((s, s), Image.LANCZOS) for s in sizes]
    imgs[-1].save(os.path.join(OUT, "icon.ico"), sizes=[(s, s) for s in sizes], append_images=imgs[:-1])
    for s in (32, 48, 64, 96):
        (small if s <= 32 else big).resize((s, s), Image.LANCZOS).save(os.path.join(OUT, f"logo{s}.png"))
    big.resize((512, 512), Image.LANCZOS).save(os.path.join(OUT, "logo512.png"))
    print("saved to", os.path.abspath(OUT))


if __name__ == "__main__":
    main()
